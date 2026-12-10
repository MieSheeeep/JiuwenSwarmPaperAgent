"""Cooperative run control, brief loading and five-stage mapping."""

import json
from datetime import datetime, timezone
from pathlib import Path

FIVE_STAGES = ("topic_breakdown", "literature", "method", "writing", "analysis")
STAGE_TO_START = {
    "topic_breakdown": "ideation", "literature": "literature", "method": "method",
    "writing": "writing", "analysis": "analysis",
}
LEGACY_STAGES = ("ideation", "literature", "method", "experiments",
                 "analysis", "writing", "review")
BUDGET_PRESETS = {
    "quick": {"max_llm_calls": 50, "max_total_tokens": 600000,
              "stage_budgets": {"initial_impl": {"max_steps": 3, "num_drafts": 1,
                                                 "max_debug_depth": 1},
                                "baseline_tuning": {"max_steps": 2, "num_drafts": 1,
                                                    "max_debug_depth": 1},
                                "creative_research": {"max_steps": 2, "num_drafts": 1,
                                                      "max_debug_depth": 1},
                                "ablation_and_plotting": {"max_steps": 2, "num_drafts": 1,
                                                          "max_debug_depth": 1}}},
    "standard": {"max_llm_calls": 70, "max_total_tokens": 1200000, "stage_budgets": None},
    "deep": {"max_llm_calls": 100, "max_total_tokens": 2500000, "stage_budgets": None},
}
DEFAULT_BRIEF = {"topic": "", "agent_axis": "auto", "language": "en",
                 "extra_requirements": "", "budget_preset": "standard",
                 "supplements": []}


class RunPaused(RuntimeError):
    """Raised at a cooperative checkpoint when a pause was requested."""

    def __init__(self, stage):
        super().__init__(f"Run paused before {stage}")
        self.stage = stage


class RunCancelled(RuntimeError):
    """Raised at a cooperative checkpoint when a cancel was requested."""

    def __init__(self, stage):
        super().__init__(f"Run cancelled before {stage}")
        self.stage = stage


def _now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path, fallback=None):
    path = Path(path)
    if not path.is_file():
        return fallback
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback
    return value if isinstance(value, dict) else fallback


def read_control(run_dir):
    value = read_json(Path(run_dir) / "control.json", {})
    return {"state": value.get("state", "running"), "updated_at": value.get("updated_at")}


def write_control(run_dir, state):
    if state not in {"running", "pause_requested", "cancel_requested"}:
        raise ValueError("Unknown control state: " + state)
    write_json(Path(run_dir) / "control.json", {"state": state, "updated_at": _now()})
    return state


def check_control(run_dir, stage):
    state = read_control(run_dir)["state"]
    if state == "pause_requested":
        raise RunPaused(stage)
    if state == "cancel_requested":
        raise RunCancelled(stage)


def load_brief(run_dir):
    data = read_json(Path(run_dir) / "brief.json", {})
    brief = dict(DEFAULT_BRIEF)
    for key in DEFAULT_BRIEF:
        if key in data:
            brief[key] = data[key]
    if "language" not in data:
        # Empty means "not explicitly chosen"; resolve_language() then follows the topic.
        brief["language"] = ""
    supplements = brief.get("supplements")
    brief["supplements"] = supplements if isinstance(supplements, list) else []
    return brief


def save_brief(run_dir, brief):
    write_json(Path(run_dir) / "brief.json", brief)
    return brief


def add_supplement(run_dir, note, stage=""):
    brief = load_brief(run_dir)
    entry = {"id": f"s{len(brief['supplements']) + 1:03d}", "ts": _now(),
             "stage": stage, "note": str(note).strip()}
    brief["supplements"].append(entry)
    save_brief(run_dir, brief)
    return entry


def supplement_text(brief, limit=8):
    entries = brief.get("supplements") or []
    if not entries:
        return ""
    return "\n".join(f"- [{item.get('stage') or 'all'}] {item.get('note', '')}"
                     for item in entries[-limit:])


def brief_payload(brief):
    """Non-secret brief fields forwarded to every stage prompt."""
    return {
        "topic": brief.get("topic", ""), "agent_axis": brief.get("agent_axis", "auto"),
        "language": brief.get("language") or "en",
        "extra_requirements": brief.get("extra_requirements", ""),
        "supplements": supplement_text(brief),
    }


def apply_preset(run_dir, preset):
    """Write stage budgets and return the budget fields for Config."""
    selected = BUDGET_PRESETS.get(str(preset), BUDGET_PRESETS["standard"])
    budgets = selected.get("stage_budgets")
    if budgets:
        write_json(Path(run_dir) / "stage_budgets.json", budgets)
    return {"max_llm_calls": selected["max_llm_calls"],
            "max_total_tokens": selected["max_total_tokens"],
            "stage_budgets": str(Path(run_dir) / "stage_budgets.json") if budgets else None}