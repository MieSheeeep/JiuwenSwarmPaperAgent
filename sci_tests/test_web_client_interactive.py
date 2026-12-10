"""Interactive web-client contracts: settings, events, pause/resume, revise, bundle."""

import io
import json
import threading
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

import pytest

from sci_agent import web
from sci_agent.control import read_control
from sci_agent.events import EventBus


@contextmanager
def console(runs_dir):
    with web.make_server(runs_dir, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield build_opener(ProxyHandler({})), f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def write(root, relative, data):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def post(opener, url, payload):
    body = json.dumps(payload).encode("utf-8")
    request = Request(url, body, {"Content-Type": "application/json"})
    return opener.open(request, timeout=8)


def test_settings_are_saved_and_masked(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "SETTINGS_PATH", tmp_path / ".sci_agent_local.json")
    with console(tmp_path / "runs") as (opener, base):
        with post(opener, base + "/api/settings", {
            "provider": "deepseek", "api_base_url": "https://api.deepseek.com/v1",
            "model_name": "deepseek-chat", "api_key": "sk-secret-1234",
        }) as response:
            data = json.load(response)
        assert data["has_api_key"] is True
        assert data["api_key_hint"].endswith("1234")
        assert "sk-secret" not in json.dumps(data)
        with opener.open(base + "/api/settings", timeout=8) as response:
            public = json.load(response)
        assert "sk-secret-1234" not in json.dumps(public)
        assert public["model_name"] == "deepseek-chat"
    stored = json.loads((tmp_path / ".sci_agent_local.json").read_text(encoding="utf-8"))
    assert stored["api_key"] == "sk-secret-1234"



def test_events_incremental_polling(tmp_path):
    run = tmp_path / "run1"
    run.mkdir()
    write(run, "run_summary.json", {"status": "running", "five_stage": "literature",
                                    "progress_pct": 30})
    bus = EventBus(run, "topic_breakdown")
    bus.emit("thinking", "思考一", "第一条")
    bus.set_stage("literature").emit("action", "检索完成", "第二条")
    with console(tmp_path) as (opener, base):
        with opener.open(base + "/api/runs/run1/events?after=1", timeout=8) as response:
            data = json.load(response)
    assert [event["seq"] for event in data["events"]] == [2]
    assert data["events"][0]["kind"] == "action"
    assert data["five_stage"] == "literature" and data["progress_pct"] == 30
    assert data["status"] == "running"


def test_pause_supplement_and_resume(tmp_path, monkeypatch):
    launched = []

    def fake_launch(output, mode, topic, live_arxiv):
        launched.append((output.name, mode, topic, live_arxiv))

    monkeypatch.setattr(web, "launch", fake_launch)
    run = tmp_path / "run1"
    run.mkdir()
    write(run, "run_summary.json", {"status": "running", "mode": "offline", "topic": "t"})
    with console(tmp_path) as (opener, base):
        with post(opener, base + "/api/runs/run1/pause", {}) as response:
            assert response.status == 202
        assert read_control(run)["state"] == "pause_requested"
        with post(opener, base + "/api/runs/run1/supplement",
                  {"note": "必须加入 memory baseline", "stage": "method"}) as response:
            assert response.status == 202
        with post(opener, base + "/api/runs/run1/resume", {}) as response:
            assert response.status == 202
        time.sleep(0.2)
    brief = json.loads((run / "brief.json").read_text(encoding="utf-8"))
    assert brief["supplements"][0]["note"].startswith("必须")
    assert read_control(run)["state"] == "running"
    plan = json.loads((run / "resume_plan.json").read_text(encoding="utf-8"))
    assert plan["resume"] is True
    assert launched == [("run1", "offline", "t", False)]


def test_revise_cascade_and_only_stage(tmp_path, monkeypatch):
    launched = []
    monkeypatch.setattr(web, "launch", lambda output, mode, topic, live_arxiv:
                        launched.append(output.name))
    run = tmp_path / "run1"
    run.mkdir()
    write(run, "run_summary.json", {
        "status": "complete", "mode": "offline", "topic": "t",
        "completed_stages": ["ideation", "literature", "method", "experiments",
                             "analysis", "writing", "review"],
    })
    write(run, "method_spec.json", {"steps": [{"name": "read"}]})
    write(run, "paper.md", "# Paper")
    with console(tmp_path) as (opener, base):
        with post(opener, base + "/api/runs/run1/revise",
                  {"stage": "method", "instruction": "换更强基线", "cascade": True}) as response:
            assert response.status == 202
            result = json.load(response)
        time.sleep(0.2)
    revisions = json.loads((run / "revisions.json").read_text(encoding="utf-8"))
    assert revisions[0]["stage"] == "method" and revisions[0]["cascade"] is True
    assert (run / revisions[0]["snapshot"]).is_dir()
    assert (run / revisions[0]["snapshot"] / "method_spec.json").is_file()
    summary = json.loads((run / "run_summary.json").read_text(encoding="utf-8"))
    assert summary["completed_stages"] == ["ideation", "literature"]
    plan = json.loads((run / "resume_plan.json").read_text(encoding="utf-8"))
    assert plan["start_from"] == "method"
    assert result["stage"] == "method"

    with console(tmp_path) as (opener, base):
        with post(opener, base + "/api/runs/run1/revise",
                  {"stage": "analysis", "instruction": "补充可靠性审计", "cascade": False}):
            pass
        time.sleep(0.2)
    plan = json.loads((run / "resume_plan.json").read_text(encoding="utf-8"))
    assert plan["only_stage"] == "analysis"
    summary = json.loads((run / "run_summary.json").read_text(encoding="utf-8"))
    assert "analysis" not in summary["completed_stages"]


def test_bundle_zip_excludes_local_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "SETTINGS_PATH", tmp_path / ".sci_agent_local.json")
    (tmp_path / ".sci_agent_local.json").write_text(
        json.dumps({"api_key": "sk-secret-1234"}), encoding="utf-8")
    run = tmp_path / "run1"
    run.mkdir()
    write(run, "paper.md", "# Paper")
    write(run, "results.json", {"primary_metric": {"value": 0.7}})
    write(run, "review/review_v1.json", {"decision": "Borderline reject"})
    with console(tmp_path) as (opener, base):
        with opener.open(base + "/api/runs/run1/bundle.zip", timeout=8) as response:
            payload = response.read()
    archive = zipfile.ZipFile(io.BytesIO(payload))
    names = archive.namelist()
    assert "paper.md" in names and "results.json" in names
    assert "review/review_v1.json" in names
    assert not any(".sci_agent_local" in name for name in names)
    assert b"sk-secret-1234" not in payload

def test_page_contains_brief_form_and_search_tree_preview():
    from sci_agent import web

    html = Path(web.__file__).read_text(encoding="utf-8")
    for anchor in ('name="agent_axis"', 'name="language"', 'name="budget_preset"',
                   'name="extra_requirements"', "search_tree.png", "print-paper",
                   'name="compile_pdf"', 'name="selection_policy"',
                   'name="bfts_creative_research_max_steps"',
                   'name="papers_per_source"', 'name="pdf_fulltext_limit"',
                   'name="pdf_excerpt_chars"', 'name="experiment_timeout"',
                   'name="review_ensemble_round2"'):
        assert anchor in html, anchor


def test_presets_endpoint_and_custom_hyperparams_persisted(tmp_path, monkeypatch):
    from urllib.error import HTTPError

    from sci_agent.control import BUDGET_PRESETS, apply_preset

    launched = []
    monkeypatch.setattr(web, "launch", lambda output, mode, topic, live_arxiv: launched.append(output.name))

    def total_steps(preset_name):
        return sum(stage["max_steps"] for stage in BUDGET_PRESETS[preset_name]["stage_budgets"].values())

    assert total_steps("quick") < total_steps("standard") < total_steps("deep")

    with console(tmp_path) as (opener, base):
        with opener.open(base + "/api/presets", timeout=8) as response:
            presets = json.load(response)
        assert set(presets) == {"quick", "standard", "deep"}
        assert presets["deep"]["stage_budgets"]["creative_research"]["max_steps"] == 10

        custom_budgets = {
            "initial_impl": {"max_steps": 6, "num_drafts": 2, "max_debug_depth": 2},
            "baseline_tuning": {"max_steps": 7, "num_drafts": 3, "max_debug_depth": 2},
            "creative_research": {"max_steps": 9, "num_drafts": 4, "max_debug_depth": 3},
            "ablation_and_plotting": {"max_steps": 5, "num_drafts": 2, "max_debug_depth": 2},
        }
        with post(opener, base + "/api/runs", {
            "mode": "offline",
            "topic": "Custom BFTS hyperparameters test",
            "brief": {
                "budget_preset": "standard",
                "stage_budgets": custom_budgets,
                "selection_policy": "ucb_explore",
                "papers_per_source": 16,
                "pdf_fulltext_limit": 10,
                "pdf_excerpt_chars": 10000,
                "experiment_timeout": 240,
                "max_llm_calls": 180,
                "max_total_tokens": 3000000,
                "review_ensemble_round2": True,
            },
        }) as response:
            assert response.status == 202
            run_id = json.load(response)["id"]

        run_dir = tmp_path / run_id
        saved_budgets = json.loads((run_dir / "stage_budgets.json").read_text(encoding="utf-8"))
        assert saved_budgets == custom_budgets
        # apply_preset must NOT overwrite existing custom stage_budgets.json
        apply_preset(run_dir, "quick")
        assert json.loads((run_dir / "stage_budgets.json").read_text(encoding="utf-8")) == custom_budgets

        with opener.open(base + f"/api/runs/{run_id}", timeout=8) as response:
            detail = json.load(response)
        assert detail["stage_budgets"] == custom_budgets
        assert detail["brief"]["selection_policy"] == "ucb_explore"
        assert detail["brief"]["papers_per_source"] == 16
        assert detail["brief"]["experiment_timeout"] == 240

        bad_budgets = {**custom_budgets, "creative_research": {"max_steps": 2, "num_drafts": 5, "max_debug_depth": 1}}
        with pytest.raises(HTTPError) as exc_info:
            post(opener, base + "/api/runs", {
                "mode": "offline",
                "topic": "Invalid budgets",
                "brief": {"stage_budgets": bad_budgets},
            })
        assert exc_info.value.code == 400


def test_bfts_ucb_explore_and_visual_review_feedback(tmp_path):
    from sci_agent.bfts import BestFirstTreeSearch, StageBudget
    from sci_agent.reviewer import ReviewerAgent
    from sci_agent.skills import Skills
    from sci_agent.tree import SolutionTree

    tree = SolutionTree(tmp_path / "ucb")
    n1 = tree.add("creative_research", "draft", None, "draft1")
    n1.status = "ok"
    n1.primary_metric = {"name": "acc", "direction": "max", "value": 0.80}
    n2 = tree.add("creative_research", "draft", None, "draft2")
    n2.status = "ok"
    n2.primary_metric = {"name": "acc", "direction": "max", "value": 0.78}
    # Expand n1 multiple times so n2 has higher UCB exploration bonus
    for idx in range(4):
        child = tree.add("creative_research", "improve", n1, f"imp{idx}")
        child.status = "ok"
        child.primary_metric = {"name": "acc", "direction": "max", "value": 0.75}
    budget = StageBudget(max_steps=8, num_drafts=2, max_debug_depth=2)
    greedy = BestFirstTreeSearch(tree, "creative_research", budget, selection_policy="best_first")
    ucb = BestFirstTreeSearch(tree, "creative_research", budget, selection_policy="ucb_explore")
    assert greedy.select()[1].node_id == n1.node_id
    assert ucb.select()[1].node_id == n2.node_id

    class _VisualEnsembleLLM:
        def __init__(self):
            self.stages = []

        def complete(self, stage, skill, payload):
            self.stages.append(stage)
            if stage == "meta_review":
                return {"Decision": "Accept"}
            return {
                "scores": {"Originality": 3, "Quality": 3, "Clarity": 3, "Significance": 3, "Overall": 6, "Confidence": 4},
                "Strengths": ["Clear protocol."],
                "Questions": ["Any ablations?"],
                "Weaknesses": [{"section": "Method", "issue": "Minor notation", "recommendation": "Clarify"}],
                "Decision": "Accept",
            }

        def review_figures(self, paths):
            return {"status": "ok", "findings": [
                {"figure": "fig1.png", "issue": "Legend overlaps bars", "recommendation": "Move legend outside"}
            ]}

    llm = _VisualEnsembleLLM()
    rev_dir = tmp_path / "rev"
    rev_dir.mkdir()
    reviewer = ReviewerAgent(llm, Skills(rev_dir), rev_dir)
    r1 = reviewer.review("paper", [], {}, ["figures/fig1.png"], round_number=1)
    assert any(item.get("source") == "visual_review" and "fig1.png" in item["issue"] for item in r1["Weaknesses"])
    r2 = reviewer.review("paper v2", [], {}, ["figures/fig1.png"], round_number=2, ensemble=True)
    assert len(r2["panel"]) == 3
    assert "cold_review_methodology" in llm.stages and "meta_review" in llm.stages


def test_stream_failure_falls_back_to_json(tmp_path, monkeypatch):
    from urllib.error import URLError

    from sci_agent.config import Config
    from sci_agent.llm import OpenAICompatibleLLM

    llm = OpenAICompatibleLLM(Config(api_key="k", model_name="m", timeout=5), tmp_path)

    def broken(*args, **kwargs):
        raise URLError("stream unsupported")

    monkeypatch.setattr(llm, "_stream_complete", broken)
    monkeypatch.setattr(llm, "_complete", lambda *args, **kwargs: {"ok": True})
    assert llm.complete("stage", "skill", {}, stream=True) == {"ok": True}