import json
from io import BytesIO
from threading import get_ident
from types import SimpleNamespace

import pytest

from sci_agent import jiuwen_runtime, llm
from sci_agent.config import Config
from sci_agent.jiuwen_bridge import rail_capabilities
from sci_agent.jiuwen_runtime import openjiuwen_version, run_stage_workflow, runtime_capabilities
from sci_agent.literature import _pdf_excerpt
from sci_agent.orchestrator import ResearchOrchestrator


def test_jiuwen_runtime_capabilities_and_workflow_record(tmp_path):
    caps = runtime_capabilities()
    rail_caps = rail_capabilities()
    assert rail_caps["jiuwen_rails"] is True
    assert rail_caps["workflow_engine"] == caps["workflow_engine"]
    assert rail_caps["llm_client"] == caps["llm_client"]
    assert rail_caps["pdf_parser"] == caps["pdf_parser"]

    root = tmp_path / "oj-e2e"
    summary = ResearchOrchestrator(
        Config(topic="Adaptive Context Compression for Long-Horizon LLM Agents", mode="offline", timeout=30),
        root,
    ).run()
    assert summary["status"] == "complete"
    wf_file = root / "jiuwen_workflow.json"
    assert wf_file.is_file()
    wf_record = json.loads(wf_file.read_text(encoding="utf-8"))
    assert wf_record["status"] == "completed"
    assert wf_record["nodes"] == [
        "ideation", "literature", "method", "experiments", "analysis", "writing", "review"
    ]
    if openjiuwen_version() is not None:
        assert wf_record["engine"] == "openjiuwen.core.workflow.Workflow"
        assert wf_record["openjiuwen_sdk"] is True
        assert summary["jiuwen_runtime"]["openjiuwen_sdk"] is True


@pytest.mark.parametrize("fallback", [False, True])
def test_jiuwen_workflow_unwraps_original_exception(tmp_path, monkeypatch, fallback):
    if fallback:
        monkeypatch.setattr(jiuwen_runtime, "openjiuwen_version", lambda: None)
    else:
        pytest.importorskip("openjiuwen")
    with pytest.raises(ValueError, match="stage_boom"):
        run_stage_workflow(
            [("step_a", lambda: (_ for _ in ()).throw(ValueError("stage_boom")))],
            run_dir=tmp_path,
        )
    wf_record = json.loads((tmp_path / "jiuwen_workflow.json").read_text(encoding="utf-8"))
    assert wf_record["status"] == "stopped"


def test_workflow_passes_total_timeout_and_runs_stage_off_loop(tmp_path, monkeypatch):
    pytest.importorskip("openjiuwen")
    from openjiuwen.core.workflow import Workflow

    observed = {}
    original = Workflow._execute_with_timeout

    async def check_timeout(self, task, timeout):
        observed["timeout"] = timeout
        observed["loop_thread"] = get_ident()
        return await original(self, task, timeout)

    monkeypatch.setattr(Workflow, "_execute_with_timeout", check_timeout)
    record = run_stage_workflow(
        [("step_a", lambda: observed.update(stage_thread=get_ident()))],
        run_dir=tmp_path,
    )
    assert record["state"] == "COMPLETED"
    assert observed["timeout"] > 60
    assert observed["stage_thread"] != observed["loop_thread"]


def test_workflow_rejects_noncomplete_sdk_result(tmp_path, monkeypatch):
    pytest.importorskip("openjiuwen")
    from openjiuwen.core.workflow import Workflow
    from openjiuwen.core.workflow.base import WorkflowExecutionState

    async def interrupted(self, inputs, session):
        return SimpleNamespace(state=WorkflowExecutionState.INPUT_REQUIRED)

    monkeypatch.setattr(Workflow, "invoke", interrupted)
    with pytest.raises(RuntimeError, match="INPUT_REQUIRED"):
        run_stage_workflow([("step_a", lambda: None)], run_dir=tmp_path)
    record = json.loads((tmp_path / "jiuwen_workflow.json").read_text(encoding="utf-8"))
    assert record["status"] == "stopped"
    assert record["state"] == "INPUT_REQUIRED"


def test_pdf_excerpt_does_not_extract_images(tmp_path, monkeypatch):
    pymupdf = pytest.importorskip("pymupdf")
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "figure.pdf"
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "PDF excerpt")
        image = b"P6\n1 1\n255\n\xff\x00\x00"
        page.insert_image((72, 100, 144, 172), stream=image)
        document.save(path)
    assert _pdf_excerpt(path, limit=11) == "PDF excerpt"
    assert not (tmp_path / "images").exists()


def test_resume_preserves_completed_review_gate(tmp_path):
    class RejectingLLM(llm.OfflineMockLLM):
        @staticmethod
        def _answer(stage, payload):
            answer = llm.OfflineMockLLM._answer(stage, payload)
            if stage.startswith("cold_review"):
                answer["Decision"] = "Reject"
                answer["scores"] = dict.fromkeys(answer["scores"], 2)
            return answer

    config = Config(topic="Adaptive Context Compression for Long-Horizon LLM Agents", compile_pdf=True)
    root = tmp_path / "rejected"
    original = ResearchOrchestrator(config, root, RejectingLLM()).run()
    assert original["status"] == "needs_revision"
    fields = ("quality_gate", "review_decision", "review_overall", "pdf_status")
    for use_artifacts in (False, True):
        if use_artifacts:
            checkpoint = {key: value for key, value in original.items() if key not in fields}
            checkpoint["status"] = "running"
            (root / "run_summary.json").write_text(json.dumps(checkpoint), encoding="utf-8")
        resumed = ResearchOrchestrator(config, root).run(resume=True)
        assert resumed["status"] == "needs_revision"
        assert {key: resumed[key] for key in fields} == {key: original[key] for key in fields}


def test_openjiuwen_llm_preserves_metadata(tmp_path, monkeypatch):
    sdk = pytest.importorskip("openjiuwen.core.foundation.llm")
    monkeypatch.delenv("SCI_AGENT_DISABLE_JIUWEN_LLM", raising=False)

    class Client:
        def __init__(self, model_config, model_client_config):
            assert model_client_config.use_shared_llm_http_client is False
            assert model_client_config.max_retries == 0

        async def invoke(self, messages, **kwargs):
            return SimpleNamespace(content='{"ok": true}', finish_reason="length",
                                   reasoning_content="Retained reasoning")

    monkeypatch.setattr(sdk, "OpenAIModelClient", Client)
    endpoint = "https://example.invalid/v1/chat/completions"
    body = {"model": "mock", "messages": [{"role": "user", "content": "hello"}]}
    response = jiuwen_runtime.invoke_openjiuwen_llm(body, endpoint, "fake")
    assert response["choices"][0]["finish_reason"] == "length"
    assert response["choices"][0]["message"]["reasoning_content"] == "Retained reasoning"
    body["messages"][0]["content"] = [{"type": "text", "text": "block"}]
    assert jiuwen_runtime.invoke_openjiuwen_llm(body, endpoint, "fake") is None

    client = llm.OpenAICompatibleLLM(Config(topic="test", model_name="mock", api_key="fake"), tmp_path)
    with pytest.raises(ValueError, match="truncated"):
        client._complete("ideation", "skill", "input", "mock", endpoint, "fake")
    event = json.loads(client.log.read_text(encoding="utf-8"))
    assert event["transport"] == jiuwen_runtime.JIUWEN_LLM_TRANSPORT


def test_post_json_falls_back_only_before_sdk_request(tmp_path, monkeypatch):
    calls = []

    def fail(*args, **kwargs):
        raise TimeoutError("response timed out")

    def urlopen(*args, **kwargs):
        calls.append("urllib")
        return BytesIO(b'{"choices": [{"message": {"content": "{}"}}]}')

    monkeypatch.setattr(llm, "invoke_openjiuwen_llm", fail)
    monkeypatch.setattr(llm, "urlopen", urlopen)
    client = llm.OpenAICompatibleLLM(Config(topic="test", model_name="mock", api_key="fake"), tmp_path)
    with pytest.raises(RuntimeError, match="response timed out"):
        client.complete("ideation", "skill", {})
    assert calls == []
    monkeypatch.setattr(llm, "invoke_openjiuwen_llm", lambda *args, **kwargs: None)
    assert client.complete("ideation", "skill", {}) == {}
    assert calls == ["urllib"]
    events = [json.loads(line) for line in client.log.read_text(encoding="utf-8").splitlines()]
    assert [event["transport"] for event in events] == [jiuwen_runtime.JIUWEN_LLM_TRANSPORT, "urllib"]
