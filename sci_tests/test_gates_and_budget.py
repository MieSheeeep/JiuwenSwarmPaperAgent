"""Closed-loop admission gates, review gates, budget caps and writeup boundaries."""

import io
import json
import subprocess
import sys

import pytest

from sci_agent import llm as llm_module
from sci_agent.__main__ import main
from sci_agent.analysis import analyze_results, summarize
from sci_agent.bfts import ExperimentManager, StageBudget
from sci_agent.config import Config
from sci_agent.ideation import IdeationAgent, _validate_candidate
from sci_agent.llm import OfflineMockLLM, OpenAICompatibleLLM
from sci_agent.literature import review_literature
from sci_agent.method import validate_spec
from sci_agent.orchestrator import ResearchOrchestrator
from sci_agent.reviewer import ReviewerAgent, enforce_decision_gate, validate
from sci_agent.skills import Skills
from sci_agent.writeup import SECTIONS, WriteupAgent, _tex


TOPIC = "Budget-aware evidence selection for retrieval agents"


def _scores(overall, dimension=3, confidence=3):
    return {"Originality": dimension, "Quality": dimension, "Clarity": dimension,
            "Significance": dimension, "Overall": overall, "Confidence": confidence}


def _review(scores, *, section="Method", issue="Shared issue", recommendation="Add baseline",
            decision="Reject"):
    return {"scores": scores, "Strengths": ["Matched comparisons."], "Questions": ["Is it robust?"],
            "Weaknesses": [{"section": section, "issue": issue,
                            "recommendation": recommendation}],
            "Decision": decision}


def _candidate(min_delta=None):
    metric = {"name": "mean recall", "direction": "max", "benchmark": "paired-benchmark"}
    if min_delta is not None:
        metric["min_delta"] = min_delta
    return {
        "title": "A candidate", "problem": "A problem", "hypothesis": "A hypothesis",
        "method_design": "A method", "baselines": ["baseline"], "ablation_plan": ["ablation"],
        "evaluation_metric": metric,
    }


# ---------------------------------------------------------------------------
# Ideation admission gate and citation retry
# ---------------------------------------------------------------------------

class _LowScoreLLM(OfflineMockLLM):
    @staticmethod
    def _answer(stage, payload):
        answer = OfflineMockLLM._answer(stage, payload)
        if stage == "novelty_reflection":
            answer["scores"] = dict.fromkeys(answer["scores"], 3)
        return answer


def test_low_total_score_is_blocked_by_admission_gate(tmp_path):
    with pytest.raises(ValueError, match="below the admission threshold"):
        IdeationAgent(_LowScoreLLM(), Skills(tmp_path), tmp_path).run(TOPIC)


def test_min_total_score_must_be_a_nonnegative_integer(tmp_path):
    with pytest.raises(ValueError, match="min_total_score"):
        IdeationAgent(_LowScoreLLM(), Skills(tmp_path), tmp_path, min_total_score=-1)
    with pytest.raises(ValueError, match="min_total_score"):
        IdeationAgent(_LowScoreLLM(), Skills(tmp_path), tmp_path, min_total_score=True)


class _InvalidCiteLLM(OfflineMockLLM):
    def __init__(self, run_dir=None):
        super().__init__(run_dir)
        self.reflection_calls = 0

    def complete(self, stage, skill, payload):
        if stage == "novelty_reflection":
            self.reflection_calls += 1
            answer = OfflineMockLLM._answer(stage, payload)
            answer["cite_keys"] = ["not-a-valid-key"]
            return answer
        return super().complete(stage, skill, payload)


def test_invalid_cite_keys_retry_twice_then_raise(tmp_path):
    model = _InvalidCiteLLM()
    with pytest.raises(ValueError, match="at least one valid literature key"):
        IdeationAgent(model, Skills(tmp_path), tmp_path).run(TOPIC)
    assert model.reflection_calls == 3


def test_min_delta_is_normalized_and_rejects_invalid_values():
    defaulted = _candidate()
    _validate_candidate(defaulted)
    assert defaulted["evaluation_metric"]["min_delta"] == 0.0

    normalized = _candidate(min_delta=2)
    _validate_candidate(normalized)
    assert normalized["evaluation_metric"]["min_delta"] == 2.0
    assert isinstance(normalized["evaluation_metric"]["min_delta"], float)

    for bad in (-0.1, float("nan"), "0.5", True):
        with pytest.raises(ValueError, match="min_delta"):
            _validate_candidate(_candidate(min_delta=bad))


def test_config_rejects_nonpositive_budget_caps():
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="positive integer or None"):
            Config(max_llm_calls=bad)
        with pytest.raises(ValueError, match="positive integer or None"):
            Config(max_total_tokens=bad)
    assert Config(max_llm_calls=None, max_total_tokens=None).max_llm_calls is None


def test_cli_budget_flags_override_config(monkeypatch, tmp_path, capsys):
    captured = {}

    def fake_run(self, *, reserved=False, **kwargs):
        captured["config"] = self.config
        captured["reserved"] = reserved
        return {"status": "complete"}

    monkeypatch.setattr(ResearchOrchestrator, "run", fake_run)
    monkeypatch.setattr(sys, "argv", [
        "sci_agent", "run", "--mode", "offline", "--topic", TOPIC,
        "--output", str(tmp_path / "cli"), "--max-llm-calls", "3",
        "--max-total-tokens", "100", "--strict",
    ])
    assert main() == 0
    config = captured["config"]
    assert config.max_llm_calls == 3 and config.max_total_tokens == 100
    assert config.strict is True and config.topic == TOPIC
    assert json.loads(capsys.readouterr().out)["status"] == "complete"


def test_cli_doctor_reports_dependencies(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["sci_agent", "doctor"])
    assert main() in (0, 1)
    report = json.loads(capsys.readouterr().out)
    assert set(report["dependencies"]) == {"numpy", "scipy", "sklearn", "matplotlib", "pytest"}
    assert isinstance(report["offline_ready"], bool)


# ---------------------------------------------------------------------------
# Reviewer deduplication, strict section mapping and decision gate
# ---------------------------------------------------------------------------

class _DecisionLLM:
    def __init__(self, decision):
        self.decision = decision
        self.calls = 0

    def complete(self, stage, skill, payload):
        self.calls += 1
        return {"Decision": self.decision}


def test_meta_review_merges_recommendations_from_duplicate_issues(tmp_path):
    agent = ReviewerAgent(_DecisionLLM("Reject"), Skills(tmp_path), tmp_path)
    panel = [
        _review(_scores(4), issue="Shared  Issue", recommendation="Add baseline"),
        _review(_scores(4), issue="shared issue", recommendation="Report variance"),
        _review(_scores(4), issue="Different issue", recommendation="Clarify notation"),
    ]
    result = agent._meta_review(panel)
    assert len(result["Weaknesses"]) == 2
    merged = next(item for item in result["Weaknesses"] if item["section"] == "Method"
                  and item["issue"] == "Shared  Issue")
    assert merged["recommendation"] == "Add baseline / Report variance"
    assert result["decision"] == "Reject"
    assert "gate_overridden" not in result


def test_validate_rejects_unmapped_section_instead_of_defaulting_to_method():
    review = _review(_scores(4), section="Appendix")
    with pytest.raises(ValueError, match="Cannot map review section"):
        validate(review)


def test_validate_keeps_case_insensitive_and_substring_section_mapping():
    exact = _review(_scores(4), section="METHOD")
    validate(exact)
    assert exact["Weaknesses"][0]["section"] == "Method"

    fuzzy = _review(_scores(4), section="methods")
    validate(fuzzy)
    assert fuzzy["Weaknesses"][0]["section"] == "Method"


def test_low_score_accept_is_overridden_by_programmatic_gate():
    assert enforce_decision_gate(_scores(4), "Accept") == ("Reject", "Accept", True)
    assert enforce_decision_gate(_scores(5.5, dimension=2), "Accept") == (
        "Borderline reject", "Accept", True)
    assert enforce_decision_gate(_scores(8, dimension=1), "Accept") == ("Reject", "Accept", True)
    assert enforce_decision_gate(_scores(6, dimension=3), "Accept") == ("Accept", "Accept", False)
    assert enforce_decision_gate(_scores(4), "Reject") == ("Reject", "Reject", False)


class _RoundTwoLLM:
    def complete(self, stage, skill, payload):
        assert stage == "cold_review"
        return _review(_scores(5), decision="Accept")


def test_second_round_review_applies_gate_and_records_override(tmp_path):
    agent = ReviewerAgent(_RoundTwoLLM(), Skills(tmp_path), tmp_path)
    answer = agent.review("revised paper", [], {}, [], round_number=2)
    assert answer["decision"] == "Borderline reject"
    assert answer["Decision"] == "Borderline reject"
    assert answer["gate_overridden"] is True
    assert answer["llm_decision"] == "Accept"
    saved = json.loads((tmp_path / "review" / "review_v2.json").read_text(encoding="utf-8"))
    assert saved["decision"] == "Borderline reject" and saved["gate_overridden"] is True


# ---------------------------------------------------------------------------
# BFTS probe pruning, pivot and min_delta gain gate
# ---------------------------------------------------------------------------

def _install_fake_execute(monkeypatch, status="ok"):
    sequence = iter(status) if isinstance(status, (list, tuple)) else None

    def fake_execute(manager, node, code, metric):
        current = next(sequence) if sequence is not None else status
        payload = json.loads(code) if code else {"value": 0.0}
        path = manager.root / node.code_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code or "", encoding="utf-8")
        node.status = current
        execution = manager.root / "executions" / node.node_id
        execution.mkdir(parents=True, exist_ok=True)
        stderr = execution / "stderr.txt"
        stderr.write_text("" if current == "ok" else "boom", encoding="utf-8")
        node.attempts.append({"returncode": 0 if current == "ok" else 1,
                              "runtime_sec": 0.0,
                              "stderr_path": stderr.relative_to(manager.root).as_posix()})
        if current == "ok":
            node.primary_metric = {**metric, "value": float(payload["value"])}
            result = {"main_table": [], "ablation_table": [],
                      "primary_metric": node.primary_metric,
                      "protocol": {}, "failure_analysis": {}}
            result_path = execution / "results.json"
            result_path.write_text(json.dumps(result), encoding="utf-8")
            node.result_path = result_path.relative_to(manager.root).as_posix()
        manager.tree.save()

    monkeypatch.setattr(ExperimentManager, "_execute", fake_execute)


def _manager(tmp_path, monkeypatch, model, budgets):
    monkeypatch.setattr("sci_agent.bfts.plot_tree", lambda *args, **kwargs: None)
    manager = ExperimentManager(model, Skills(tmp_path), tmp_path, timeout=5)
    manager.budgets = budgets
    return manager


class _ScriptedLLM:
    def __init__(self, value_for, *, pivot=None, no_go=False):
        self.value_for = value_for
        self.pivot = pivot
        self.no_go = no_go
        self.calls = []

    def complete(self, stage, skill, payload):
        self.calls.append((payload["stage"], payload["step"], payload["action"]))
        if self.no_go:
            return {"action": "no_go"}
        answer = {"code": json.dumps({"value": self.value_for(payload["stage"],
                                                               payload["step"])})}
        if self.pivot == (payload["stage"], payload["step"]):
            answer["probe_decision"] = "pivot"
        return answer


def _idea(min_delta):
    return {"topic": TOPIC, "evaluation_metric": {
        "name": "mean recall", "direction": "max", "benchmark": "unit", "min_delta": min_delta}}


def test_probe_no_go_prunes_the_stage(tmp_path, monkeypatch):
    _install_fake_execute(monkeypatch)
    manager = _manager(tmp_path, monkeypatch, _ScriptedLLM(lambda *_: 0.5, no_go=True),
                       {"initial_impl": StageBudget(2, 1)})
    with pytest.raises(RuntimeError, match="probe no_go"):
        manager.run(_idea(0.0))
    stage = json.loads((tmp_path / "bfts_tree.json").read_text(encoding="utf-8"))["stages"][0]
    assert stage["status"] == "pruned" and stage["reason"] == "probe_no_go"


def test_probe_pivot_forces_a_new_seed_draft(tmp_path, monkeypatch):
    _install_fake_execute(monkeypatch)
    model = _ScriptedLLM(lambda *_: 0.5, pivot=("baseline_tuning", 2))
    manager = _manager(tmp_path, monkeypatch, model, {"baseline_tuning": StageBudget(4, 2)})
    manager.run(_idea(0.0))
    assert model.calls == [
        ("baseline_tuning", 0, "draft"),
        ("baseline_tuning", 1, "draft"),
        ("baseline_tuning", 2, "improve"),
        ("baseline_tuning", 3, "draft"),
    ]


@pytest.mark.parametrize("min_delta,creative_values", [
    (0.05, [0.60, 0.60, 0.61, 0.61]),
    (0.0, [0.60, 0.60, 0.60, 0.60]),
])
def test_creative_gain_below_min_delta_prunes_the_stage(tmp_path, monkeypatch,
                                                       min_delta, creative_values):
    _install_fake_execute(monkeypatch)

    def value_for(stage, step):
        values = [0.50, 0.55, 0.60, 0.60] if stage == "baseline_tuning" else creative_values
        return values[min(step, len(values) - 1)]

    manager = _manager(tmp_path, monkeypatch, _ScriptedLLM(value_for), {
        "baseline_tuning": StageBudget(3, 2),
        "creative_research": StageBudget(4, 2),
    })
    with pytest.raises(RuntimeError, match="did not meet min_delta"):
        manager.run(_idea(min_delta))
    stages = json.loads((tmp_path / "bfts_tree.json").read_text(encoding="utf-8"))["stages"]
    creative = next(stage for stage in stages if stage["id"] == "creative_research")
    assert creative["status"] == "pruned" and creative["reason"] == "min_delta_not_met"


def test_failed_initial_drafts_without_debug_leaf_are_pruned(tmp_path, monkeypatch):
    _install_fake_execute(monkeypatch, status="buggy")
    manager = _manager(tmp_path, monkeypatch, _ScriptedLLM(lambda *_: 0.5),
                       {"baseline_tuning": StageBudget(3, 2, 0)})
    with pytest.raises(RuntimeError, match="no working draft"):
        manager.run(_idea(0.0))
    stage = json.loads((tmp_path / "bfts_tree.json").read_text(encoding="utf-8"))["stages"][0]
    assert stage["status"] == "pruned" and stage["reason"] == "initial_drafts_failed"


def test_successful_debug_after_failed_drafts_is_not_pruned_early(tmp_path, monkeypatch):
    """Two buggy drafts plus a debug leaf that turns ok must not trigger initial_drafts_failed."""
    _install_fake_execute(monkeypatch, status=["buggy", "buggy", "buggy", "ok"])
    manager = _manager(tmp_path, monkeypatch, _ScriptedLLM(lambda *_: 0.5),
                       {"initial_impl": StageBudget(5, 2, 2)})
    results, figures, champion = manager.run(_idea(0.0))
    stage = json.loads((tmp_path / "bfts_tree.json").read_text(encoding="utf-8"))["stages"][0]
    assert stage["status"] == "complete", stage
    assert stage["reason"] != "initial_drafts_failed", stage
    assert champion


# ---------------------------------------------------------------------------
# Orchestrator hard reject and degraded fallback
# ---------------------------------------------------------------------------

class _HardRejectLLM(OfflineMockLLM):
    @staticmethod
    def _answer(stage, payload):
        answer = OfflineMockLLM._answer(stage, payload)
        if stage.startswith("cold_review"):
            answer["Decision"] = "Reject"
            answer["scores"] = _scores(4, dimension=2)
        return answer


def test_hard_reject_blocks_pdf_compilation_and_marks_needs_revision(tmp_path):
    root = tmp_path / "rejected"
    summary = ResearchOrchestrator(
        Config(topic=TOPIC, compile_pdf=True), root, _HardRejectLLM()).run()
    assert summary["status"] == "needs_revision"
    assert summary["review_decision"] == "Reject"
    assert summary["quality_gate"] == "blocked"
    assert summary["pdf_status"]["status"] == "blocked_by_review"
    assert not (root / "paper.pdf").exists()
    blocked = json.loads((root / "pdf_status.json").read_text(encoding="utf-8"))
    assert blocked == {"status": "blocked_by_review", "decision": "Reject",
                       "log": "pdf_status.json"}
    on_disk = json.loads((root / "run_summary.json").read_text(encoding="utf-8"))
    assert on_disk["status"] == "needs_revision"
    assert on_disk["review_decision"] == "Reject" and on_disk["quality_gate"] == "blocked"
    assert (root / "review" / "revision_diff_v2.json").is_file()
    assert "review" in summary["completed_stages"]


class _BrokenReviewLLM(OfflineMockLLM):
    def complete(self, stage, skill, payload):
        if stage.startswith("cold_review"):
            raise RuntimeError("review service offline")
        return super().complete(stage, skill, payload)


def test_failure_after_writing_degrades_instead_of_crashing(tmp_path):
    root = tmp_path / "degraded"
    summary = ResearchOrchestrator(Config(topic=TOPIC), root, _BrokenReviewLLM()).run()
    assert summary["status"] == "degraded"
    assert summary["failed_stage"] == "review"
    assert "review service offline" in summary["error"]
    assert "writing" in summary["completed_stages"]
    assert "review" not in summary["completed_stages"]
    on_disk = json.loads((root / "run_summary.json").read_text(encoding="utf-8"))
    assert on_disk["status"] == "degraded" and on_disk["failed_stage"] == "review"


def test_strict_mode_still_raises_after_writing(tmp_path):
    with pytest.raises(RuntimeError, match="review service offline"):
        ResearchOrchestrator(Config(topic=TOPIC, strict=True), tmp_path / "strict",
                             _BrokenReviewLLM()).run()


# ---------------------------------------------------------------------------
# LLM call and token budget caps
# ---------------------------------------------------------------------------

def _provider(usage):
    def open_request(request, timeout):
        body = json.dumps({
            "choices": [{"message": {"content": json.dumps({"ok": True})},
                         "finish_reason": "stop"}],
            "usage": usage,
        })
        return io.BytesIO(body.encode())
    return open_request


def test_llm_call_budget_blocks_extra_calls(monkeypatch, tmp_path):
    monkeypatch.setenv("SCI_AGENT_DISABLE_JIUWEN_LLM", "1")
    monkeypatch.setattr(llm_module, "urlopen", _provider({"total_tokens": 20}))
    client = OpenAICompatibleLLM(
        Config(mode="live", api_key="k", model_name="m", max_llm_calls=1), tmp_path)
    assert client.complete("first", "skill", {}) == {"ok": True}
    assert client.spent_calls == 1
    with pytest.raises(RuntimeError, match="LLM budget exceeded: calls 1/1"):
        client.complete("second", "skill", {})
    events = [json.loads(line) for line in
              (tmp_path / "llm_calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events[-1]["status"] == "budget_exceeded"
    assert events[-1]["budget_kind"] == "calls" and events[-1]["limit"] == 1


def test_llm_token_budget_uses_reported_usage(monkeypatch, tmp_path):
    monkeypatch.setenv("SCI_AGENT_DISABLE_JIUWEN_LLM", "1")
    monkeypatch.setattr(llm_module, "urlopen", _provider({"total_tokens": 20}))
    client = OpenAICompatibleLLM(
        Config(mode="live", api_key="k", model_name="m", max_total_tokens=10), tmp_path)
    assert client.complete("first", "skill", {}) == {"ok": True}
    assert client.spent_tokens == 20
    with pytest.raises(RuntimeError, match="LLM budget exceeded: tokens 20/10"):
        client.complete("second", "skill", {})
    events = [json.loads(line) for line in
              (tmp_path / "llm_calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events[-1]["status"] == "budget_exceeded"
    assert events[-1]["budget_kind"] == "tokens" and events[-1]["spent"] == 20


# ---------------------------------------------------------------------------
# Writeup refine boundaries and Unicode escaping
# ---------------------------------------------------------------------------

RESULTS = {
    "primary_metric": {"name": "mean recall", "direction": "max", "value": 0.6},
    "main_table": [{"Method": "ours", "Recall": 0.6}],
    "ablation_table": [{"Variant": "base", "Recall": 0.5}],
    "protocol": {"trials": 10, "budget": 5, "candidates_per_trial": 20,
                 "proposed_auxiliary_weight_clean": 0.6,
                 "proposed_auxiliary_weight_noisy": 0.2, "baseline_weight": 0.5},
    "failure_analysis": {"noisy_recall": 0.4, "clean_recall": 0.7},
}


class _RevisionLLM:
    def complete(self, stage, skill, payload):
        assert stage == "revise_section"
        return {"text": payload["text"] + " Revised for the reviewer."}


def test_refine_creates_review_directory_and_writes_round_two_artifacts(tmp_path):
    agent = WriteupAgent(_RevisionLLM(), Skills(tmp_path), tmp_path)
    agent.title = "Gate test"
    agent.sections = {name: f"{name} body." for name in SECTIONS}
    agent.context = {"papers": [], "results": RESULTS, "figures": []}
    agent.citation_keys = set()
    assert not (tmp_path / "review").exists()

    revised = agent.refine("original manuscript", [
        {"section": "Method", "issue": "Underspecified", "recommendation": "Add detail"},
    ], round_number=2)

    review = tmp_path / "review"
    assert (review / "draft_v2.md").read_text(encoding="utf-8") == "original manuscript"
    assert (review / "revision_diff_v2.json").is_file()
    assert not (review / "draft.md").exists() and not (review / "revision_diff.json").exists()
    diff = json.loads((review / "revision_diff_v2.json").read_text(encoding="utf-8"))
    assert diff["changed_sections"] == ["Method"]
    assert "Revised for the reviewer." in revised
    assert "Method body. Revised for the reviewer." in revised


def test_tex_escapes_common_unicode_symbols():
    symbols = {"≥": r"$\geq$", "≤": r"$\leq$", "±": r"$\pm$", "×": r"$\times$",
               "÷": r"$\div$", "≈": r"$\approx$", "≠": r"$\neq$", "→": r"$\rightarrow$",
               "←": r"$\leftarrow$", "↔": r"$\leftrightarrow$", "∞": r"$\infty$",
               "—": "---", "–": "--"}
    assert _tex("".join(symbols)) == "".join(symbols.values())
    assert _tex("recall ≥ 0.5") == r"recall $\geq$ 0.5"


class _UnusedLLM:
    def complete(self, stage, skill, payload):
        raise AssertionError("compile must not call the model on success")


def test_compile_prefers_xelatex_for_cjk_manuscript(monkeypatch, tmp_path):
    (tmp_path / "paper.tex").write_text("中文摘要", encoding="utf-8")
    calls = []

    def run(args, *, cwd, capture_output, timeout):
        calls.append(args[0])
        if args[0] == "xelatex":
            (cwd / "paper.pdf").write_bytes(b"%PDF-1.7")
        return subprocess.CompletedProcess(args, 0, b"ok", b"")

    monkeypatch.setattr("sci_agent.writeup.shutil.which", lambda name: name)
    monkeypatch.setattr("sci_agent.writeup.subprocess.run", run)
    status = WriteupAgent(_UnusedLLM(), Skills(tmp_path), tmp_path).compile(True, 5)
    assert status["status"] == "compiled"
    assert calls[0] == "xelatex"

# ---------------------------------------------------------------------------
# Five-stage pipeline: topic breakdown, literature review, method, analysis
# ---------------------------------------------------------------------------

BREAKDOWN_KEYS = ("problem", "agent_axis", "agent_link", "subquestions", "variables",
                  "metric", "constraints", "risks", "falsifiable_prediction")


def test_topic_breakdown_is_recorded_with_agent_axis(tmp_path):
    agent = IdeationAgent(OfflineMockLLM(tmp_path), Skills(tmp_path), tmp_path, min_total_score=0)
    papers, idea = agent.run(TOPIC)
    assert papers
    assert idea["agent_axis"] in ("context_engineering", "memory_engine", "self_evolution")
    assert idea["agent_link"]
    breakdown = json.loads((tmp_path / "topic_breakdown.json").read_text(encoding="utf-8"))
    assert all(key in breakdown for key in BREAKDOWN_KEYS)


def test_topic_breakdown_rejects_unknown_agent_axis(tmp_path):
    agent = IdeationAgent(OfflineMockLLM(tmp_path), Skills(tmp_path), tmp_path)
    breakdown = {"problem": "p", "agent_axis": "other", "agent_link": "l",
                 "subquestions": ["q"], "variables": ["v"], "metric": "m",
                 "constraints": ["c"], "risks": ["r"], "falsifiable_prediction": "f"}
    with pytest.raises(ValueError, match="agent_axis"):
        agent._validate_breakdown(breakdown, TOPIC)


def test_literature_review_audits_every_paper(tmp_path):
    papers = [
        {"cite_key": "arxiv2305_14788", "title": "Adapting Language Models to Compress Contexts",
         "abstract": "context compression for agents", "arxiv_id": "2305.14788",
         "authors": ["A"], "year": 2023},
        {"cite_key": "arxiv2310_05736", "title": "Prompt Compression",
         "abstract": "budgeted token pruning", "arxiv_id": "2310.05736",
         "authors": ["B"], "year": 2023},
    ]
    report = review_literature(OfflineMockLLM(tmp_path), Skills(tmp_path), tmp_path, TOPIC, papers,
                               source="offline_bundled")
    assert report["paper_count"] == 2 and report["verified"] == 2
    assert {item["cite_key"] for item in report["papers"]} == {"arxiv2305_14788", "arxiv2310_05736"}
    assert (tmp_path / "literature" / "review.json").is_file()


def test_method_spec_requires_baseline_and_ablation_bindings():
    idea = {"baselines": ["Uniform", "Signal"], "ablation_plan": ["No aux"]}
    step = {"name": "read", "operation": "read", "description": "d",
            "inputs": ["i"], "outputs": ["o"]}
    spec = {"steps": [step, dict(step), dict(step)], "hyperparameters": {"budget": 8},
            "complexity": "O(n)", "baseline_map": {"Uniform": "u", "Signal": "s"},
            "ablation_map": {"No aux": "n"}, "predictions": ["p"]}
    assert len(validate_spec(spec, idea)["steps"]) == 3
    with pytest.raises(ValueError, match="misses baselines"):
        validate_spec({**spec, "baseline_map": {"Uniform": "u"}}, idea)
    with pytest.raises(ValueError, match="misses ablations"):
        validate_spec({**spec, "ablation_map": {}}, idea)


RESULTS = {
    "primary_metric": {"name": "recall", "direction": "max", "value": 0.7},
    "main_table": [{"Method": "Proposed", "Recall": 0.7, "SE": 0.01},
                   {"Method": "Signal", "Recall": 0.6, "SE": 0.01}],
    "ablation_table": [{"Method": "No aux", "Recall": 0.6, "SE": 0.01}],
    "protocol": {"trials": 100, "budget": 8},
}


def test_analysis_rejects_numbers_absent_from_results(tmp_path):
    stats = summarize(RESULTS)
    assert stats["proposed"]["recall"] == 0.7 and stats["best_baseline"]["recall"] == 0.6

    class Good:
        def complete(self, stage, skill, payload):
            current = payload["stats"]
            evidence = (f"{current['proposed']['recall']:.3f} vs "
                        f"{current['best_baseline']['recall']:.3f}")
            return {"findings": [{"claim": "c", "evidence": evidence, "implication": "i"}],
                    "caveats": ["proxy"]}

    class Bad(Good):
        def complete(self, stage, skill, payload):
            return {"findings": [{"claim": "c", "evidence": "9.999", "implication": "i"}],
                    "caveats": ["proxy"]}

    idea = {"baselines": ["Signal"], "ablation_plan": ["No aux"]}
    report = analyze_results(Good(), Skills(tmp_path), tmp_path, idea, {}, RESULTS)
    assert report["linked_llm"] is True and report["findings"]
    with pytest.raises(ValueError, match="unrecorded number"):
        analyze_results(Bad(), Skills(tmp_path), tmp_path, idea, {}, RESULTS)


def test_pipeline_records_five_stage_order(tmp_path):
    config = Config(topic=TOPIC, mode="offline", timeout=5)
    summary = ResearchOrchestrator(config, tmp_path / "run").run()
    assert summary["completed_stages"][:5] == ["ideation", "literature", "method",
                                               "experiments", "analysis"]
    assert summary["agent_axis"] in ("context_engineering", "memory_engine", "self_evolution")
    assert summary["method_steps"] >= 3
    assert summary["analysis_findings"] >= 1
    assert (tmp_path / "run" / "method_spec.json").is_file()
    assert (tmp_path / "run" / "analysis.json").is_file()

def test_summarize_locates_metric_column_by_primary_name():
    results = {
        "primary_metric": {"name": "mean accuracy", "direction": "max"},
        "main_table": [{"Method": "Proposed", "Accuracy": 0.9, "SE": 0.012,
                        "Noisy": 0.85, "Clean": 0.94},
                       {"Method": "Baseline", "Accuracy": 0.8, "SE": 0.011}],
        "ablation_table": [{"Method": "No aux", "Accuracy": 0.81, "SE": 0.011}],
        "protocol": {"trials": 600, "budget": 8},
    }
    stats = summarize(results)
    assert stats["metric_column"] == "Accuracy"
    assert stats["proposed"]["recall"] == 0.9
    assert abs(stats["ablation_gaps"]["No aux"] - 0.09) < 1e-9
    assert any(abs(value - 12.5) < 1e-6 for value in stats["recorded_values"])
    for value in (0.012, 0.85, 0.94, 0.011):
        assert value in stats["recorded_values"]


def test_analysis_accepts_se_and_percentage_evidence(tmp_path):
    results = {
        "primary_metric": {"name": "f1", "direction": "max"},
        "main_table": [{"Method": "Proposed", "F1": 0.8, "SE": 0.02},
                       {"Method": "Baseline", "F1": 0.64, "SE": 0.02}],
        "ablation_table": [],
        "protocol": {},
    }

    class PercentLLM:
        def complete(self, stage, skill, payload):
            current = payload["stats"]
            evidence = (f"F1 {current['proposed']['recall']:.3f} vs "
                        f"{current['best_baseline']['recall']:.3f}; "
                        f"SE {current['proposed']['se']:.3f}; "
                        f"relative {current['relative_gain'] * 100:.1f}%")
            return {"findings": [{"claim": "c", "evidence": evidence, "implication": "i"}],
                    "caveats": ["proxy"]}

    report = analyze_results(PercentLLM(), Skills(tmp_path), tmp_path,
                             {"baselines": [], "ablation_plan": []}, {}, results)
    assert report["linked_llm"] is True


def test_summarize_rejects_ambiguous_metric_columns():
    results = {"primary_metric": {"name": "unknown", "direction": "max"},
               "main_table": [{"Method": "A", "X": 1.0, "Y": 2.0}],
               "ablation_table": []}
    with pytest.raises(ValueError, match="Cannot locate"):
        summarize(results)

def test_topic_breakdown_retries_with_schema_feedback(tmp_path):
    class FlakyBreakdown(OfflineMockLLM):
        calls = 0

        @classmethod
        def _answer(cls, stage, payload):
            if stage == "topic_breakdown":
                cls.calls += 1
                if cls.calls == 1:
                    return {"problem": "incomplete"}
            return OfflineMockLLM._answer(stage, payload)

    model = FlakyBreakdown(tmp_path)
    IdeationAgent(model, Skills(tmp_path), tmp_path, min_total_score=0).run(TOPIC)
    assert model.calls == 2
    assert (tmp_path / "topic_breakdown.json").is_file()


def test_llm_post_json_retries_and_keeps_budget_single_charge(tmp_path, monkeypatch):
    import io
    from urllib.error import HTTPError

    llm = OpenAICompatibleLLM(Config(api_key="k", model_name="m", timeout=5), tmp_path)
    calls, sleeps = [], []

    def flaky(request, timeout):
        calls.append(1)
        if len(calls) < 3:
            raise HTTPError(request.full_url, 429, "rate", {}, None)
        body = {"choices": [{"message": {"content": "{}"}}]}
        return io.BytesIO(json.dumps(body).encode("utf-8"))

    monkeypatch.setattr("sci_agent.llm.urlopen", flaky)
    monkeypatch.setattr("sci_agent.llm.sleep", lambda seconds: sleeps.append(seconds))
    answer = llm._post_json({"model": "m", "messages": []}, "http://x", "k", "stage")
    assert answer["choices"][0]["message"]["content"] == "{}"
    assert sleeps == [1.0, 2.0]
    assert llm.spent_calls == 0


def test_llm_post_json_drops_response_format_on_400(tmp_path, monkeypatch):
    import io
    from urllib.error import HTTPError

    llm = OpenAICompatibleLLM(Config(api_key="k", model_name="m", timeout=5), tmp_path)
    seen = []

    def bad_format(request, timeout):
        body = json.loads(request.data)
        seen.append(body)
        if "response_format" in body:
            raise HTTPError(request.full_url, 400, "bad", {}, None)
        payload = {"choices": [{"message": {"content": "{}"}}]}
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr("sci_agent.llm.urlopen", bad_format)
    llm._post_json({"model": "m", "messages": [], "response_format": {"type": "json_object"}},
                   "http://x", "k", "stage")
    assert len(seen) == 2 and "response_format" not in seen[1]


def test_analysis_direction_min_and_recursive_recorded_values():
    results = {
        "primary_metric": {"name": "mean latency", "direction": "min", "value": 12.0},
        "main_table": [{"Method": "Proposed", "Latency": 12.0, "SE": 0.5},
                       {"Method": "Baseline", "Latency": 20.0, "SE": 0.8}],
        "ablation_table": [{"Method": "No gate", "Latency": 18.0}],
        "protocol": {"trials": 100, "budget": 8},
        "failure_analysis": {"p95": 25.0},
    }
    stats = summarize(results)
    assert stats["direction"] == "min"
    assert abs(stats["absolute_gain"] - 8.0) < 1e-9
    assert abs(stats["ablation_gaps"]["No gate"] - 6.0) < 1e-9
    assert stats["proposed"]["noisy"] is None and stats["noise_gap"] is None
    for value in (100.0, 25.0, 12.0, 20.0, 18.0):
        assert value in stats["recorded_values"]


def test_method_spec_is_injected_into_bfts_payloads(tmp_path, monkeypatch):
    class CaptureLLM:
        def __init__(self):
            self.payloads = []

        def complete(self, stage, skill, payload):
            self.payloads.append(payload)
            value = 0.6 if payload["stage"] == "creative_research" else 0.4
            return {"code": json.dumps({"value": value})}

    _install_fake_execute(monkeypatch)
    model = CaptureLLM()
    manager = ExperimentManager(model, Skills(tmp_path), tmp_path, timeout=5)
    manager.budgets = {stage: StageBudget(2, 1) for stage in
                       ("initial_impl", "baseline_tuning", "creative_research",
                        "ablation_and_plotting")}
    spec = {"steps": [{"name": "read", "operation": "read", "description": "d",
                       "inputs": ["i"], "outputs": ["o"]}],
            "hyperparameters": {"budget": 8}, "complexity": "O(n)"}
    idea = {"topic": TOPIC, "evaluation_metric": {"name": "recall", "direction": "max",
                                                  "benchmark": "b", "min_delta": 0.0},
            "baselines": ["Uniform"], "ablation_plan": ["No aux"]}
    monkeypatch.setattr("sci_agent.bfts.plot_tree", lambda *args, **kwargs: None)
    manager.run(idea, method_spec=spec)
    assert model.payloads
    assert all(payload.get("method_spec") == spec for payload in model.payloads)