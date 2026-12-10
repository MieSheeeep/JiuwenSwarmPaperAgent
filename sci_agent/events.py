"""Append-only structured event log shared by the orchestrator, LLM and web client."""

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

FIVE_STAGES = ("topic_breakdown", "literature", "method", "writing", "analysis")
STAGE_PROGRESS = {
    "topic_breakdown": (0, 20),
    "literature": (20, 40),
    "method": (40, 60),
    "writing": (60, 80),
    "analysis": (80, 100),
}
KINDS = ("stage_start", "thinking", "llm_stream", "action", "artifact",
         "paused", "resumed", "revised", "error", "complete")
_LOCK = threading.Lock()


def _now():
    return datetime.now(timezone.utc).isoformat()


def _read_last_seq(path):
    if not path.is_file():
        return 0
    last = 0
    with path.open("r", encoding="utf-8") as stream:
        for line in stream:
            try:
                last = max(last, int(json.loads(line).get("seq", 0)))
            except (ValueError, TypeError):
                continue
    return last


class EventBus:
    """Write events with a monotonic sequence number inside one run directory."""

    def __init__(self, run_dir, five_stage="topic_breakdown", substage=""):
        if five_stage not in FIVE_STAGES:
            raise ValueError("Unknown five_stage: " + five_stage)
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.run_dir / "events.jsonl"
        self.five_stage = five_stage
        self.substage = substage
        self._seq = None

    def set_stage(self, five_stage, substage=""):
        if five_stage not in FIVE_STAGES:
            raise ValueError("Unknown five_stage: " + five_stage)
        self.five_stage = five_stage
        self.substage = substage
        return self

    def _next_seq(self):
        if self._seq is None:
            self._seq = _read_last_seq(self.path)
        self._seq += 1
        return self._seq

    def emit(self, kind, title, detail="", *, five_stage=None, substage=None,
             progress_pct=None):
        if kind not in KINDS:
            raise ValueError("Unknown event kind: " + kind)
        stage = five_stage or self.five_stage
        start, end = STAGE_PROGRESS[stage]
        percent = progress_pct if progress_pct is not None else start
        percent = max(0, min(100, int(percent)))
        with _LOCK:
            event = {
                "seq": self._next_seq(), "ts": _now(), "five_stage": stage,
                "substage": substage if substage is not None else self.substage,
                "kind": kind, "title": str(title), "detail": detail,
                "progress_pct": percent,
            }
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, ensure_ascii=False) + "\n")
        return event

    def stage_start(self, substage="", detail="", progress_pct=None):
        return self.emit("stage_start", f"开始 {five_stage_label(self.five_stage)}",
                         detail, substage=substage, progress_pct=progress_pct)

    def artifact(self, relative, title=None):
        return self.emit("artifact", title or f"产物：{relative}", relative)


def five_stage_label(stage):
    return {"topic_breakdown": "选题拆解", "literature": "文献调研",
            "method": "方法设计", "writing": "论文撰写",
            "analysis": "结果分析"}.get(stage, stage)


def read_events(run_dir, after_seq=0, limit=200):
    """Read events strictly after a cursor; safe for concurrent polling."""
    path = Path(run_dir) / "events.jsonl"
    if not path.is_file():
        return []
    events = []
    with _LOCK:
        with path.open("r", encoding="utf-8") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                    seq = int(event.get("seq", 0))
                except (ValueError, TypeError):
                    continue
                if seq <= int(after_seq):
                    continue
                events.append(event)
                if len(events) >= int(limit):
                    break
    return events


def last_seq(run_dir):
    return _read_last_seq(Path(run_dir) / "events.jsonl")