import json

import pytest


def test_guard_uses_upstream_and_traces_mutation(tmp_path, monkeypatch):
    from sci_agent import jiuwen_bridge as bridge
    from upstream_jiuwen_rails.common import context_budget, versioned_memory

    def capture(function):
        def wrapper(*args, **kwargs):
            calls.add(function.__name__)
            return function(*args, **kwargs)
        return wrapper

    calls = set()
    monkeypatch.setattr(bridge, "_sdk_rails", lambda: None)
    monkeypatch.setattr(context_budget, "select_history", capture(context_budget.select_history))
    monkeypatch.setattr(versioned_memory, "select_records", capture(versioned_memory.select_records))
    guard = bridge.JiuwenRailGuard(tmp_path)
    messages = [{"role": "user", "content": "original"}]
    audit = guard.begin("test", messages)
    messages[0]["content"] = "changed"
    with pytest.raises(RuntimeError, match="Frozen messages"):
        guard.finish(audit, messages, usage={"prompt_tokens": 9})
    before, after = map(json.loads, (tmp_path / "rail_trace.jsonl").read_text().splitlines())
    assert calls == {"select_history", "select_records"}
    assert len(before["frozen_messages_sha256"]) == 64
    assert after["frozen_messages_sha256"] == before["frozen_messages_sha256"]
    assert after["frozen_messages_verified"] is False
    assert after["usage"] == {"prompt_tokens": 9}
