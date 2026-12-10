"""Live-product readiness: skills, schema retries, filtering, and LaTeX assets."""

import io
import json

from pathlib import Path

import pytest

from sci_agent.analysis import analyze_results, summarize
from sci_agent.bfts import ExperimentManager, StageBudget
from sci_agent.config import Config
from sci_agent.ideation import IdeationAgent
from sci_agent.literature import filter_literature, review_literature
from sci_agent.llm import OfflineMockLLM, OpenAICompatibleLLM
from sci_agent.method import design_method
from sci_agent.orchestrator import ResearchOrchestrator
from sci_agent.skills import Skills
from sci_agent.writeup import SECTIONS, WriteupAgent

TOPIC = "Adaptive Context Compression for Long-Horizon LLM Agents"
SKILL_ROOT = Path(__file__).resolve().parent.parent / "sci_skills"


class _FakeSkills:
    def __init__(self):
        self.loads = []

    def load(self, stage, *names):
        self.loads.append((stage, names))
        return "skill"


class _ScriptedLLM:
    """Return the queued responses in order, recording every call."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    def complete(self, stage, skill, payload):
        self.calls += 1
        return self.answers[min(self.calls - 1, len(self.answers) - 1)]


def test_required_skill_files_exist_and_are_clean():
    for name in ("ideation_and_novelty", "literature_review", "method_design",
                 "result_analysis", "bfts_experiment_manager", "ablation_and_plotting"):
        text = (SKILL_ROOT / f"{name}.md").read_text(encoding="utf-8")
        assert text.strip(), name
    plotting = (SKILL_ROOT / "ablation_and_plotting.md").read_text(encoding="utf-8")
    assert "1200 x 700" in plotting and "1200 ?" not in plotting


def test_literature_review_loads_its_own_skill(tmp_path):
    skills = _FakeSkills()
    papers = [{"cite_key": "k1", "title": "t", "abstract": "a", "arxiv_id": "2301.00001"}]
    review_literature(OfflineMockLLM(tmp_path), skills, tmp_path, TOPIC, papers)
    assert ("literature_review", ("literature_review",)) in skills.loads


def test_method_design_loads_its_own_skill(tmp_path):
    skills = _FakeSkills()
    idea = {"baselines": ["Uniform"], "ablation_plan": ["No aux"]}
    design_method(OfflineMockLLM(tmp_path), skills, tmp_path, idea, [])
    assert ("method_design", ("method_design",)) in skills.loads


def test_analysis_loads_result_analysis_skill(tmp_path):
    skills = _FakeSkills()
    results = {
        "primary_metric": {"name": "recall", "direction": "max"},
        "main_table": [{"Method": "Proposed", "Recall": 0.7},
                       {"Method": "Baseline", "Recall": 0.6}],
        "ablation_table": [],
    }
    analyze_results(OfflineMockLLM(tmp_path), skills, tmp_path,
                    {"baselines": [], "ablation_plan": []}, {}, results)
    assert ("analysis", ("result_analysis",)) in skills.loads


def test_analysis_handles_non_recall_metrics_both_directions():
    accuracy = summarize({
        "primary_metric": {"name": "mean accuracy", "direction": "max"},
        "main_table": [{"Method": "Proposed", "Accuracy": 0.9, "SE": 0.01},
                       {"Method": "Baseline", "Accuracy": 0.8, "SE": 0.01}],
        "ablation_table": [{"Method": "No aux", "Accuracy": 0.81, "SE": 0.01}],
    })
    assert accuracy["metric_column"] == "Accuracy"
    assert abs(accuracy["absolute_gain"] - 0.1) < 1e-9
    latency = summarize({
        "primary_metric": {"name": "mean latency", "direction": "min"},
        "main_table": [{"Method": "Proposed", "Latency": 12.0},
                       {"Method": "Baseline", "Latency": 20.0}],
        "ablation_table": [],
    })
    assert latency["metric_column"] == "Latency"
    assert abs(latency["absolute_gain"] - 8.0) < 1e-9


def test_analysis_accepts_se_and_percent_but_rejects_invented(tmp_path):
    results = {
        "primary_metric": {"name": "f1", "direction": "max"},
        "main_table": [{"Method": "Proposed", "F1": 0.8, "SE": 0.02},
                       {"Method": "Baseline", "F1": 0.64, "SE": 0.02}],
        "ablation_table": [],
    }
    stats = summarize(results)

    class Good:
        def complete(self, stage, skill, payload):
            current = payload["stats"]
            evidence = (f"F1 {current['proposed']['value']:.3f} vs "
                        f"{current['best_baseline']['value']:.3f}; "
                        f"SE {current['proposed']['se']:.3f}; "
                        f"relative {current['relative_gain'] * 100:.1f}%")
            return {"findings": [{"claim": "c", "evidence": evidence, "implication": "i"}],
                    "caveats": ["proxy"]}

    report = analyze_results(Good(), _FakeSkills(), tmp_path,
                             {"baselines": [], "ablation_plan": []}, {}, results)
    assert report["linked_llm"] is True

    class Bad:
        def complete(self, stage, skill, payload):
            return {"findings": [{"claim": "c", "evidence": "F1 0.999", "implication": "i"}],
                    "caveats": ["proxy"]}

    with pytest.raises(ValueError, match="unrecorded number"):
        analyze_results(Bad(), _FakeSkills(), tmp_path,
                        {"baselines": [], "ablation_plan": []}, {}, results)


def test_review_literature_retries_bad_schema_once(tmp_path):
    papers = [{"cite_key": "k1", "title": "t", "abstract": "a", "arxiv_id": "2301.00001"}]
    model = _ScriptedLLM([
        {"reviews": []},
        {"reviews": [{"cite_key": "k1", "relevance": 4, "use": "compare",
                      "limitation": "abstract only"}]},
    ])
    report = review_literature(model, _FakeSkills(), tmp_path, TOPIC, papers)
    assert model.calls == 2 and report["paper_count"] == 1


def test_design_method_retries_bad_schema_once(tmp_path):
    idea = {"baselines": ["Uniform"], "ablation_plan": ["No aux"]}
    step = {"name": "read", "operation": "read", "description": "d",
            "inputs": ["i"], "outputs": ["o"]}
    model = _ScriptedLLM([
        {"steps": []},
        {"steps": [step, dict(step), dict(step)], "hyperparameters": {"budget": 8},
         "complexity": "O(n)", "baseline_map": {"Uniform": "u"},
         "ablation_map": {"No aux": "n"}, "predictions": ["p"]},
    ])
    spec = design_method(model, _FakeSkills(), tmp_path, idea, [])
    assert model.calls == 2 and len(spec["steps"]) == 3


def test_analyze_results_retries_bad_schema_once(tmp_path):
    results = {
        "primary_metric": {"name": "recall", "direction": "max"},
        "main_table": [{"Method": "Proposed", "Recall": 0.7},
                       {"Method": "Baseline", "Recall": 0.6}],
        "ablation_table": [],
    }
    stats = summarize(results)
    model = _ScriptedLLM([
        {"findings": [], "caveats": ["proxy"]},
        {"findings": [{"claim": "c", "evidence": f"{stats['proposed']['value']:.3f}",
                       "implication": "i"}], "caveats": ["proxy"]},
    ])
    report = analyze_results(model, _FakeSkills(), tmp_path,
                             {"baselines": [], "ablation_plan": []}, {}, results)
    assert model.calls == 2 and report["linked_llm"] is True


def test_topic_breakdown_retries_bad_schema_once(tmp_path):
    class Flaky(OfflineMockLLM):
        calls = 0

        @classmethod
        def _answer(cls, stage, payload):
            if stage == "topic_breakdown":
                cls.calls += 1
                if cls.calls == 1:
                    return {"problem": "incomplete"}
            return OfflineMockLLM._answer(stage, payload)

    model = Flaky(tmp_path)
    IdeationAgent(model, Skills(tmp_path), tmp_path, min_total_score=0).run(TOPIC)
    assert model.calls == 2


def test_llm_retries_without_double_charging_and_drops_response_format(tmp_path, monkeypatch):
    from urllib.error import HTTPError

    llm = OpenAICompatibleLLM(Config(api_key="k", model_name="m", timeout=5), tmp_path)
    calls, sleeps = [], []

    def flaky(request, timeout):
        calls.append(json.loads(request.data))
        if len(calls) < 3:
            raise HTTPError(request.full_url, 503, "unavailable", {}, None)
        payload = {"choices": [{"message": {"content": "{}"}}]}
        return io.BytesIO(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr("sci_agent.llm.urlopen", flaky)
    monkeypatch.setattr("sci_agent.llm.sleep", lambda seconds: sleeps.append(seconds))
    llm._post_json({"model": "m", "messages": []}, "http://x", "k", "stage")
    assert sleeps == [1.0, 2.0] and llm.spent_calls == 0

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


def test_method_spec_reaches_bfts_payloads(tmp_path, monkeypatch):
    class CaptureLLM:
        def __init__(self):
            self.payloads = []

        def complete(self, stage, skill, payload):
            self.payloads.append(payload)
            value = 0.6 if payload["stage"] == "creative_research" else 0.4
            return {"code": json.dumps({"value": value})}

    def fake_execute(manager, node, code, metric):
        script = manager.root / node.code_path
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(code or "", encoding="utf-8")
        node.status = "ok"
        node.primary_metric = {**metric, "value": json.loads(code)["value"]}
        execution = manager.root / "executions" / node.node_id
        execution.mkdir(parents=True, exist_ok=True)
        result = {"main_table": [], "ablation_table": [],
                  "primary_metric": node.primary_metric, "protocol": {}, "failure_analysis": {}}
        path = execution / "results.json"
        path.write_text(json.dumps(result), encoding="utf-8")
        node.result_path = path.relative_to(manager.root).as_posix()
        stderr = execution / "stderr.txt"
        stderr.write_text("", encoding="utf-8")
        node.attempts.append({"returncode": 0, "runtime_sec": 0.0,
                              "stderr_path": stderr.relative_to(manager.root).as_posix()})
        manager.tree.save()

    monkeypatch.setattr(ExperimentManager, "_execute", fake_execute)
    monkeypatch.setattr("sci_agent.bfts.plot_tree", lambda *args, **kwargs: None)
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
    manager.run(idea, method_spec=spec)
    assert model.payloads and all(payload["method_spec"] == spec for payload in model.payloads)


def test_literature_filter_drops_irrelevant_and_keeps_protected(tmp_path):
    review = {"papers": [{"cite_key": "a", "relevance": 4},
                         {"cite_key": "b", "relevance": 1},
                         {"cite_key": "c", "relevance": 2}]}
    papers = [{"cite_key": "a", "title": "A"}, {"cite_key": "b", "title": "B"},
              {"cite_key": "c", "title": "C"}]
    kept, report = filter_literature(review, papers, root=tmp_path)
    assert [paper["cite_key"] for paper in kept] == ["a", "c"]
    assert report["dropped"] == ["b"]
    assert (tmp_path / "literature/filtered.json").is_file()

    kept_protected, _ = filter_literature(review, papers, protected_keys={"b"})
    assert {paper["cite_key"] for paper in kept_protected} == {"a", "b", "c"}

    low = {"papers": [{"cite_key": str(index), "relevance": 1} for index in range(5)]}
    low_papers = [{"cite_key": str(index), "title": str(index)} for index in range(5)]
    kept_low, low_report = filter_literature(low, low_papers)
    assert len(kept_low) == 3 and low_report["fallback_applied"]


def test_orchestrator_filters_and_passes_literature_downstream(tmp_path, monkeypatch):
    captured = {}
    import sci_agent.orchestrator as orchestrator_module

    real_design = orchestrator_module.design_method

    def spy_design(llm, skills, root, idea, papers, literature_review=None, user_brief=None):
        captured["design"] = literature_review
        return real_design(llm, skills, root, idea, papers, literature_review, user_brief)

    monkeypatch.setattr(orchestrator_module, "design_method", spy_design)
    real_write = WriteupAgent.write

    def spy_write(self, idea, papers, tree, results, figures, **kwargs):
        captured["write"] = kwargs.get("literature_review")
        return real_write(self, idea, papers, tree, results, figures, **kwargs)

    monkeypatch.setattr(WriteupAgent, "write", spy_write)
    config = Config(topic=TOPIC, mode="offline", timeout=5)
    summary = ResearchOrchestrator(config, tmp_path / "run").run()
    assert captured["design"]["paper_count"] >= 1
    assert captured["write"] is captured["design"]
    assert "kept" in summary["literature"]
    assert (tmp_path / "run" / "literature" / "filtered.json").is_file()


def test_export_installs_iclr_assets_without_compiling(tmp_path):
    class NullLLM:
        def complete(self, *args, **kwargs):
            return {}

    agent = WriteupAgent(NullLLM(), _FakeSkills(), tmp_path)
    agent.title = "T"
    agent.sections = {name: "text" for name in SECTIONS}
    agent.context = {"papers": [], "results": {
        "main_table": [], "ablation_table": [],
        "primary_metric": {"name": "recall", "value": 0.5, "direction": "max"}}, "figures": []}
    agent.citation_keys = set()
    agent._export()
    for asset in ("iclr2025_conference.sty", "iclr2025_conference.bst",
                  "fancyhdr.sty", "natbib.sty"):
        assert (tmp_path / asset).is_file(), asset
    assert (tmp_path / "paper.tex").is_file()