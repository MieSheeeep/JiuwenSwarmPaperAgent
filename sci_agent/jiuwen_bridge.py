"""Use the retained Jiuwen rails at the synchronous sci_agent model boundary."""

import asyncio
import hashlib
import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import time_ns
from types import SimpleNamespace
from uuid import uuid4

from upstream_jiuwen_rails.common import context_budget, versioned_memory


@lru_cache(maxsize=1)
def _sdk_rails():
    # The vendored package initializer references the full upstream application.
    directory = Path(context_budget.__file__).parent / "rails"
    rails = []
    try:
        for module_name, class_name in (
            ("frozen_messages_rail", "FrozenMessagesRail"),
            ("context_budget_rail", "ContextBudgetRail"),
            ("versioned_memory_rail", "VersionedMemoryRail"),
        ):
            spec = importlib.util.spec_from_file_location(module_name, directory / f"{module_name}.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            rails.append(getattr(module, class_name))
    except (ImportError, OSError):
        return None
    return tuple(rails)


def rail_capabilities():
    from .jiuwen_runtime import runtime_capabilities

    caps = runtime_capabilities()
    return {
        "jiuwen_rails": True,
        **caps,
    }


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _estimate(text):
    return (len(text.encode("utf-8")) + 3) // 4


def _digest(messages):
    return hashlib.sha256(_json(messages).encode("utf-8")).hexdigest()


def _run_hooks(coroutine):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coroutine).result()


@dataclass
class _CallAudit:
    summary: dict
    rails: tuple
    context: SimpleNamespace


class JiuwenRailGuard:
    def __init__(self, run_dir):
        self.trace = Path(run_dir) / "rail_trace.jsonl"
        self.sdk_rails = _sdk_rails()

    def begin(self, stage, messages):
        call_id = uuid4().hex
        frozen_hash = _digest(messages)
        history = [_json(message) for message in messages]
        budget = max(1, _estimate("\n".join(history)))
        now = time_ns()
        memory = versioned_memory.VersionedMemoryStore()
        memory.append({
            "id": call_id, "entity": call_id, "attribute": "frozen_messages_sha256",
            "value": frozen_hash, "valid_at": now, "observed_at": now, "operation": "set",
        })
        query = {"entity": call_id, "attributes": ["frozen_messages_sha256"],
                 "as_of": now, "known_at": now}
        records = memory.records
        memory_budget = len(_json(records).encode("utf-8"))
        ctx = SimpleNamespace(context=None, inputs=SimpleNamespace(messages=messages))
        rails = ()
        if self.sdk_rails:
            frozen_cls, budget_cls, memory_cls = self.sdk_rails
            budget_rail = budget_cls(history, stage, "recent", budget, _estimate,
                                     context_budget.select_history)
            memory_rail = memory_cls(records, query, stage, "versioned", memory_budget,
                                     _estimate, selector=versioned_memory.select_records)
            # The SDK's frozen rail accepts text messages only. The byte-level
            # transport check below also covers structured vision messages.
            frozen_rail = (frozen_cls(messages)
                           if all(isinstance(m["content"], str) for m in messages) else None)

            async def before():
                await budget_rail.before_invoke(ctx)
                await memory_rail.before_invoke(ctx)
                if frozen_rail:
                    await frozen_rail.before_model_call(ctx)

            _run_hooks(before())
            self.verify({"frozen_messages_sha256": frozen_hash}, [
                {"role": m.role, "content": m.content} for m in ctx.inputs.messages
            ] if frozen_rail else messages)
            selected, selection = budget_rail.selected_records, memory_rail.selection
            rails = tuple(rail for rail in (frozen_rail, budget_rail, memory_rail) if rail is not None)
        else:
            selected = context_budget.select_history(history, stage, "recent", budget, _estimate)
            selection = versioned_memory.select_records(records, query, "versioned", memory_budget, _estimate)

        summary = {
            "call_id": call_id,
            "stage": stage,
            "frozen_messages_sha256": frozen_hash,
            "estimated_prompt_tokens": _estimate("\n".join(selected)),
            "context_budget_tokens": budget,
            "memory_record_ids": selection["record_ids"],
            "sdk_rails": [type(rail).__name__ for rail in rails],
        }
        self._record("before", summary)
        return _CallAudit(summary, rails, ctx)

    @staticmethod
    def verify(summary, messages):
        if _digest(messages) != summary["frozen_messages_sha256"]:
            raise RuntimeError("Frozen messages changed at the model boundary")

    def finish(self, audit, messages, usage=None, response=None):
        summary = audit.summary
        summary.update(usage=usage, frozen_messages_verified=False)
        try:
            self.verify(summary, messages)
            if audit.rails:
                audit.context.inputs.messages = messages
                audit.context.inputs.response = response

                async def after():
                    for rail in audit.rails:
                        await rail.after_model_call(audit.context)

                _run_hooks(after())
            summary["frozen_messages_verified"] = True
            return summary
        finally:
            self._record("after", summary)

    def _record(self, phase, summary):
        with self.trace.open("a", encoding="utf-8") as stream:
            stream.write(_json({"phase": phase, **summary}) + "\n")
