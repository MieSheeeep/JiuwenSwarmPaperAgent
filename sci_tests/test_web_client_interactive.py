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
                   'name="compile_pdf"'):
        assert anchor in html, anchor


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