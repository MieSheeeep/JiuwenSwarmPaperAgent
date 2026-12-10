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
STAGE_ORDER = ("initial_impl", "baseline_tuning", "creative_research", "ablation_and_plotting")
SELECTION_POLICIES = ("best_first", "ucb_explore")
BUDGET_PRESETS = {
    "quick": {
        "max_llm_calls": 60,
        "max_total_tokens": 800000,
        "experiment_timeout": 90,
        "papers_per_source": 10,
        "pdf_fulltext_limit": 3,
        "pdf_excerpt_chars": 4000,
        "selection_policy": "best_first",
        "review_ensemble_round2": True,
        "stage_budgets": {
            "initial_impl": {"max_steps": 3, "num_drafts": 1, "max_debug_depth": 1},
            "baseline_tuning": {"max_steps": 2, "num_drafts": 1, "max_debug_depth": 1},
            "creative_research": {"max_steps": 2, "num_drafts": 1, "max_debug_depth": 1},
            "ablation_and_plotting": {"max_steps": 2, "num_drafts": 1, "max_debug_depth": 1},
        },
    },
    "standard": {
        "max_llm_calls": 120,
        "max_total_tokens": 2000000,
        "experiment_timeout": 180,
        "papers_per_source": 12,
        "pdf_fulltext_limit": 8,
        "pdf_excerpt_chars": 8000,
        "selection_policy": "best_first",
        "review_ensemble_round2": True,
        "stage_budgets": {
            "initial_impl": {"max_steps": 5, "num_drafts": 1, "max_debug_depth": 2},
            "baseline_tuning": {"max_steps": 5, "num_drafts": 2, "max_debug_depth": 2},
            "creative_research": {"max_steps": 6, "num_drafts": 3, "max_debug_depth": 2},
            "ablation_and_plotting": {"max_steps": 4, "num_drafts": 1, "max_debug_depth": 2},
        },
    },
    "deep": {
        "max_llm_calls": 220,
        "max_total_tokens": 4500000,
        "experiment_timeout": 300,
        "papers_per_source": 18,
        "pdf_fulltext_limit": 12,
        "pdf_excerpt_chars": 12000,
        "selection_policy": "best_first",
        "review_ensemble_round2": True,
        "stage_budgets": {
            "initial_impl": {"max_steps": 6, "num_drafts": 2, "max_debug_depth": 3},
            "baseline_tuning": {"max_steps": 8, "num_drafts": 3, "max_debug_depth": 3},
            "creative_research": {"max_steps": 10, "num_drafts": 4, "max_debug_depth": 3},
            "ablation_and_plotting": {"max_steps": 6, "num_drafts": 2, "max_debug_depth": 2},
        },
    },
}
DEFAULT_BRIEF = {
    "topic": "",
    "agent_axis": "auto",
    "language": "en",
    "literature_sources": [],
    "extra_requirements": "",
    "budget_preset": "standard",
    "compile_pdf": False,
    "stage_budgets": None,
    "selection_policy": "best_first",
    "papers_per_source": None,
    "pdf_fulltext_limit": None,
    "pdf_excerpt_chars": None,
    "experiment_timeout": None,
    "max_llm_calls": None,
    "max_total_tokens": None,
    "review_ensemble_round2": True,
    "supplements": [],
}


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


def _int_in_range(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} 必须是 {low} 到 {high} 之间的整数")
    return value


def validate_stage_budgets(raw):
    """Validate a custom 4-stage BFTS hyperparameter mapping."""
    if not isinstance(raw, dict):
        raise ValueError("stage_budgets 必须是对象")
    unknown = set(raw) - set(STAGE_ORDER)
    if unknown:
        raise ValueError(f"包含未知 BFTS 子阶段：{', '.join(sorted(unknown))}")
    if set(raw) != set(STAGE_ORDER):
        raise ValueError("stage_budgets 必须包含全部 4 个 BFTS 子阶段")
    normalized = {}
    for stage in STAGE_ORDER:
        item = raw[stage]
        if not isinstance(item, dict):
            raise ValueError(f"{stage} 的超参数必须是对象")
        max_steps = _int_in_range(item.get("max_steps"), f"{stage}.max_steps", 1, 30)
        num_drafts = _int_in_range(item.get("num_drafts"), f"{stage}.num_drafts", 1, 10)
        max_debug_depth = _int_in_range(item.get("max_debug_depth"), f"{stage}.max_debug_depth", 0, 6)
        if num_drafts > max_steps:
            raise ValueError(f"{stage}.num_drafts ({num_drafts}) 不能大于 max_steps ({max_steps})")
        normalized[stage] = {
            "max_steps": max_steps,
            "num_drafts": num_drafts,
            "max_debug_depth": max_debug_depth,
        }
    return normalized


def validate_hyperparams(raw):
    """Validate optional research & execution hyperparameters from brief or API."""
    if not isinstance(raw, dict):
        return {}
    result = {}
    if raw.get("stage_budgets") is not None:
        result["stage_budgets"] = validate_stage_budgets(raw["stage_budgets"])
    if raw.get("selection_policy") is not None:
        policy = str(raw["selection_policy"]).strip()
        if policy not in SELECTION_POLICIES:
            raise ValueError(f"selection_policy 必须是 {', '.join(SELECTION_POLICIES)} 之一")
        result["selection_policy"] = policy
    for key, low, high in (
        ("papers_per_source", 8, 25),
        ("pdf_fulltext_limit", 0, 20),
        ("pdf_excerpt_chars", 1000, 30000),
        ("experiment_timeout", 30, 1800),
    ):
        if raw.get(key) is not None and raw.get(key) != "":
            result[key] = _int_in_range(raw[key], key, low, high)
    for key, low, high in (
        ("max_llm_calls", 10, 1000),
        ("max_total_tokens", 50000, 50000000),
    ):
        if raw.get(key) is not None and raw.get(key) != "":
            result[key] = _int_in_range(raw[key], key, low, high)
    if "review_ensemble_round2" in raw and raw["review_ensemble_round2"] is not None:
        if not isinstance(raw["review_ensemble_round2"], bool):
            raise ValueError("review_ensemble_round2 必须是布尔值")
        result["review_ensemble_round2"] = raw["review_ensemble_round2"]
    return result


def apply_preset(run_dir, preset, *, overwrite=False):
    """Write stage budgets (preserving custom ones unless overwrite=True) and return preset values."""
    selected = BUDGET_PRESETS.get(str(preset), BUDGET_PRESETS["standard"])
    budgets = selected.get("stage_budgets")
    budget_path = Path(run_dir) / "stage_budgets.json"
    if budgets and (overwrite or not budget_path.is_file()):
        write_json(budget_path, budgets)
    return {
        "max_llm_calls": selected["max_llm_calls"],
        "max_total_tokens": selected["max_total_tokens"],
        "experiment_timeout": selected["experiment_timeout"],
        "papers_per_source": selected["papers_per_source"],
        "pdf_fulltext_limit": selected["pdf_fulltext_limit"],
        "pdf_excerpt_chars": selected["pdf_excerpt_chars"],
        "selection_policy": selected["selection_policy"],
        "review_ensemble_round2": selected["review_ensemble_round2"],
        "stage_budgets": str(budget_path) if budget_path.is_file() else None,
    }