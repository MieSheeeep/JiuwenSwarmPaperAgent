"""Native openJiuwen adapters for research workflows and model calls."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable


JIUWEN_LLM_TRANSPORT = "openjiuwen.core.foundation.llm.OpenAIModelClient"


def _run_async(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


def openjiuwen_version() -> str | None:
    if importlib.util.find_spec("openjiuwen") is None:
        return None
    try:
        import openjiuwen  # type: ignore

        return getattr(openjiuwen, "__version__", "installed")
    except Exception:
        return None


def runtime_capabilities() -> dict[str, Any]:
    ver = openjiuwen_version()
    installed = ver is not None
    return {
        "openjiuwen_sdk": installed,
        "openjiuwen_version": ver,
        "workflow_engine": "openjiuwen.core.workflow.Workflow" if installed else "fallback_sequential",
        "llm_client": (
            JIUWEN_LLM_TRANSPORT
            if installed and os.environ.get("SCI_AGENT_DISABLE_JIUWEN_LLM") != "1"
            else "urllib"
        ),
        "pdf_parser": "pymupdf/pypdf (page-by-page text extraction)",
    }


def run_stage_workflow(
    stages: list[tuple[str, Callable[[], Any]]],
    *,
    run_dir: Path,
    require_jiuwen: bool = False,
    workflow_timeout: float = 7200.0,
) -> dict[str, Any]:
    """Execute ordered research stages as a native openJiuwen Workflow DAG.

    Preserves exact stage exceptions (e.g. RunPaused, RunCancelled, ValueError)
    so orchestrator error handling and resume checkpoints work identically.
    """
    ver = openjiuwen_version()
    node_names = [name for name, _ in stages]
    executed: list[str] = []
    edges: list[list[str]] = []
    record = {
        "engine": "openjiuwen.core.workflow.Workflow" if ver is not None else "fallback_sequential",
        "openjiuwen_sdk": ver is not None,
        "openjiuwen_version": ver,
        "nodes": node_names,
        "executed_nodes": executed,
        "edges": edges,
        "status": "stopped",
    }
    record_path = Path(run_dir) / "jiuwen_workflow.json"
    captured_exc: list[BaseException] = []

    try:
        if ver is None:
            if require_jiuwen:
                raise RuntimeError("openjiuwen SDK is required (--require-jiuwen) but not installed in this Python environment.")
            edges.extend([a, b] for a, b in zip(node_names, node_names[1:]))
            for stage_name, stage_fn in stages:
                stage_fn()
                executed.append(stage_name)
        else:
            _run_async(_invoke_stage_workflow(stages, run_dir, workflow_timeout, record, captured_exc))
    except BaseException:
        try:
            record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
        if captured_exc:
            raise captured_exc[0]
        raise

    record["status"] = "completed"
    record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


async def _invoke_stage_workflow(stages, run_dir, workflow_timeout, record, captured_exc):
    from openjiuwen.core.session.constants import WORKFLOW_EXECUTE_TIMEOUT
    from openjiuwen.core.session.workflow import create_workflow_session
    from openjiuwen.core.workflow import End, Start, Workflow, WorkflowComponent
    from openjiuwen.core.workflow.base import WorkflowExecutionState

    class _ResearchStageComponent(WorkflowComponent):
        def __init__(self, stage_name: str, stage_fn: Callable[[], Any]):
            self._stage_name = stage_name
            self._stage_fn = stage_fn

        async def invoke(self, inputs, session, context):
            try:
                await asyncio.to_thread(self._stage_fn)
                record["executed_nodes"].append(self._stage_name)
                return {"stage": self._stage_name, "status": "ok"}
            except Exception as exc:
                captured_exc.append(exc)
                raise

    wf = Workflow()
    wf.set_start_comp("start", Start())
    prev_id = "start"
    for stage_name, stage_fn in stages:
        wf.add_workflow_comp(
            stage_name,
            _ResearchStageComponent(stage_name, stage_fn),
            inputs_schema={"prev": f"${{{prev_id}}}"},
        )
        wf.add_connection(prev_id, stage_name)
        record["edges"].append([prev_id, stage_name])
        prev_id = stage_name
    wf.set_end_comp("end", End(), inputs_schema={"last": f"${{{prev_id}}}"})
    wf.add_connection(prev_id, "end")
    record["edges"].append([prev_id, "end"])
    record["workflow_id"] = str(
        getattr(getattr(wf, "card", None), "id", None)
        or getattr(wf, "_workflow_id", "research_pipeline")
    )
    session = create_workflow_session(envs={WORKFLOW_EXECUTE_TIMEOUT: workflow_timeout})
    out = await wf.invoke({"run_dir": str(run_dir)}, session)
    state = getattr(out, "state", None)
    record["state"] = getattr(state, "value", state)
    if captured_exc:
        raise captured_exc[0]
    if state != WorkflowExecutionState.COMPLETED or record["executed_nodes"] != record["nodes"]:
        raise RuntimeError(f"Workflow did not complete all stages (state={record['state']})")


def invoke_openjiuwen_llm(
    body: dict[str, Any],
    endpoint: str,
    api_key: str,
    timeout: float = 180.0,
) -> dict[str, Any] | None:
    """Invoke an OpenAI-compatible chat endpoint via openJiuwen's OpenAIModelClient.

    Returns an OpenAI-compatible response dict on success, or None if openJiuwen
    is unavailable or the payload uses multimodal blocks unsupported by text invoke.
    """
    if openjiuwen_version() is None:
        return None
    if os.environ.get("SCI_AGENT_DISABLE_JIUWEN_LLM") == "1":
        return None
    messages = body.get("messages") or []
    if not messages or any(
        m.get("role") not in {"system", "user"} or not isinstance(m.get("content"), str)
        for m in messages
    ):
        return None

    try:
        from openjiuwen.core.foundation.llm import (
            ModelClientConfig,
            ModelRequestConfig,
            OpenAIModelClient,
            SystemMessage,
            UserMessage,
        )
    except ImportError:
        return None

    api_base = endpoint.rstrip("/")
    if api_base.endswith("/chat/completions"):
        api_base = api_base[: -len("/chat/completions")]

    model_name = str(body.get("model") or "")
    temperature = float(body.get("temperature", 0.0))

    client_cfg = ModelClientConfig(
        client_provider="OpenAI",
        api_key=api_key,
        api_base=api_base,
        timeout=float(timeout),
        max_retries=0,
        use_shared_llm_http_client=False,
        verify_ssl=True,
    )
    req_cfg = ModelRequestConfig(
        model_name=model_name,
        temperature=temperature,
    )
    client = OpenAIModelClient(model_config=req_cfg, model_client_config=client_cfg)

    oj_messages = []
    for m in messages:
        role = m.get("role")
        content = m.get("content", "")
        if role == "system":
            oj_messages.append(SystemMessage(content=content))
        else:
            oj_messages.append(UserMessage(content=content))

    kwargs: dict[str, Any] = {}
    if body.get("response_format"):
        kwargs["response_format"] = body["response_format"]

    async def _call():
        return await client.invoke(oj_messages, model=model_name, temperature=temperature, timeout=float(timeout), **kwargs)

    reply = _run_async(_call())
    content = getattr(reply, "content", None)
    if not isinstance(content, str):
        raise ValueError("openJiuwen returned a non-text response")
    usage_obj = getattr(reply, "usage_metadata", None)
    usage = None
    if usage_obj is not None:
        prompt_t = getattr(usage_obj, "input_tokens", None) or getattr(usage_obj, "prompt_tokens", 0) or 0
        comp_t = getattr(usage_obj, "output_tokens", None) or getattr(usage_obj, "completion_tokens", 0) or 0
        total_t = getattr(usage_obj, "total_tokens", None) or (prompt_t + comp_t)
        usage = {
            "prompt_tokens": int(prompt_t),
            "completion_tokens": int(comp_t),
            "total_tokens": int(total_t),
        }
    message = {"role": "assistant", "content": content}
    reasoning = getattr(reply, "reasoning_content", None)
    if reasoning is not None:
        message["reasoning_content"] = reasoning
    return {
        "choices": [{"finish_reason": getattr(reply, "finish_reason", None), "message": message}],
        "usage": usage,
        "_transport": JIUWEN_LLM_TRANSPORT,
    }
