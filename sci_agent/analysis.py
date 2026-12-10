"""Summarize experiment results and bind every analysis claim to recorded numbers."""

import math
import re
from pathlib import Path

from .context_budget import trim_idea
from .schema_retry import call_with_schema_retry
from .tree import dump

FIGURE_PATTERN = re.compile(r"-?\d+\.\d+%?|-?\d+%")
METADATA_COLUMNS = {"Method", "方法", "模型", "方案", "Variant", "变体",
                    "SE", "Std", "标准误", "标准差", "Noisy", "Clean", "高噪", "干净"}


def _finite_numbers(value, found):
    """Recursively collect finite numbers from recorded results and stats."""
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        number = float(value)
        if math.isfinite(number):
            found.add(number)
    elif isinstance(value, dict):
        for item in value.values():
            _finite_numbers(item, found)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _finite_numbers(item, found)


def _optional_float(row, *keys):
    for key in keys:
        value = row.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        return float(value)
    return None


def _method_name(row):
    for key in ("Method", "方法", "模型", "方案", "Variant", "变体"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _is_proposed(row):
    return _method_name(row).casefold() in {"proposed", "本方法", "所提方法", "我们的方法"}


def _metric_column(rows, primary_name, primary_value=None):
    """Locate the metric column by primary metric name instead of a hardcoded label."""
    candidates = []
    for row in rows:
        for key, value in row.items():
            name = str(key)
            if name in METADATA_COLUMNS or isinstance(value, bool):
                continue
            if isinstance(value, (int, float)) and name not in candidates:
                candidates.append(name)
    if not candidates:
        raise ValueError("Result tables require a numeric metric column")
    tokens = [token for token in re.split(r"[^A-Za-z0-9]+", str(primary_name)) if token]
    for token in reversed(tokens):
        for name in candidates:
            if name.casefold() == token.casefold():
                return name
    lowered = str(primary_name).casefold()
    for name in candidates:
        if name.casefold() in lowered:
            return name
    for token in tokens:
        for name in candidates:
            if name.casefold() == token.casefold():
                return name
    if len(candidates) == 1:
        return candidates[0]
    numeric_target = isinstance(primary_value, (int, float)) and not isinstance(primary_value, bool)
    if numeric_target:
        best = min(candidates, key=lambda name: min(
            abs(float(row.get(name, math.inf)) - float(primary_value)) for row in rows))
        return best
    raise ValueError(f"Cannot locate a metric column for primary metric: {primary_name}")


def summarize(results):
    """Compute deterministic statistics from the recorded result tables."""
    if not isinstance(results, dict) or not isinstance(results.get("primary_metric"), dict):
        raise ValueError("Result analysis requires a primary_metric")
    primary = results["primary_metric"]
    main_rows = results.get("main_table") or []
    ablation_rows = results.get("ablation_table") or []
    if not main_rows:
        raise ValueError("Result analysis requires a main table")
    direction = str(primary.get("direction", "max")).strip().casefold()
    descending = direction != "min"
    metric_column = _metric_column(main_rows + ablation_rows, primary.get("name", ""),
                                   primary.get("value"))
    proposed = next((row for row in main_rows if _is_proposed(row)), None)
    if proposed is not None:
        baselines = [row for row in main_rows if row is not proposed]
    else:
        ordered = sorted(main_rows, key=lambda row: float(row.get(metric_column, 0.0)),
                         reverse=descending)
        proposed, baselines = ordered[0], ordered[1:]
    if not baselines:
        raise ValueError("Result analysis requires at least one baseline row")
    best_baseline = sorted(baselines, key=lambda row: float(row.get(metric_column, 0.0)),
                           reverse=descending)[0]
    proposed_value = float(proposed[metric_column])
    baseline_value = float(best_baseline[metric_column])
    if descending:
        absolute_gain = proposed_value - baseline_value
    else:
        absolute_gain = baseline_value - proposed_value
    relative_gain = absolute_gain / abs(baseline_value) if baseline_value else 0.0
    ablation_gaps = {}
    for row in ablation_rows:
        label = _method_name(row)
        if not label or label.casefold() == "proposed":
            continue
        value = float(row.get(metric_column, 0.0))
        ablation_gaps[label] = proposed_value - value if descending else value - proposed_value
    protocol = results.get("protocol") or {}
    noisy = _optional_float(proposed, "Noisy", "高噪")
    clean = _optional_float(proposed, "Clean", "干净")
    noise_gap = clean - noisy if clean is not None and noisy is not None else None
    stats = {
        "primary_metric": primary, "metric_column": metric_column, "direction": direction,
        "proposed": {"method": _method_name(proposed),
                     "recall": proposed_value, "value": proposed_value,
                     "metric": metric_column, "se": _optional_float(proposed, "SE", "Std", "标准误", "标准差"),
                     "noisy": noisy, "clean": clean},
        "best_baseline": {"method": _method_name(best_baseline),
                          "recall": baseline_value, "value": baseline_value,
                          "metric": metric_column, "se": _optional_float(best_baseline, "SE", "Std", "标准误", "标准差")},
        "absolute_gain": absolute_gain,
        "relative_gain": relative_gain,
        "ablation_gaps": ablation_gaps,
        "noise_gap": noise_gap,
        "trials": protocol.get("trials"),
        "budget": protocol.get("budget"),
    }
    recorded = set()
    _finite_numbers(results, recorded)
    _finite_numbers(stats, recorded)
    recorded.add(relative_gain * 100)
    stats["recorded_values"] = sorted(recorded)
    return stats


def analyze_results(llm, skills, root, idea, method_spec, results, user_brief=None):
    """Ask the model to interpret the recorded statistics, then verify its numbers."""
    stats = summarize(results)
    skill = skills.load("analysis", "result_analysis")
    report = call_with_schema_retry(
        llm, "analysis", skill,
        {"idea": trim_idea(idea), "method_spec": method_spec, "stats": stats,
         "results": results, "user_brief": user_brief or {}},
        lambda answer: validate_analysis(answer, stats))
    dump(Path(root) / "analysis.json", report)
    return report


def _matches_recorded(value, recorded):
    for number in recorded:
        if abs(value - number) <= max(5e-4, abs(number) * 5e-3):
            return True
    return False


def _matches_number_token(token, recorded):
    """Accept a recorded value in decimal, negative or percentage notation."""
    percent = token.endswith("%")
    raw = float(token[:-1] if percent else token)
    if _matches_recorded(raw, recorded):
        return True
    return percent and _matches_recorded(raw / 100.0, recorded)


def _check_numbers(text, recorded, label):
    for token in FIGURE_PATTERN.findall(text):
        if not _matches_number_token(token, recorded):
            raise ValueError(f"{label} cites an unrecorded number: {token}")


def validate_analysis(answer, stats):
    if not isinstance(answer, dict):
        raise ValueError("Analysis must be a JSON object")
    findings = answer.get("findings")
    if not isinstance(findings, list) or not findings:
        raise ValueError("Analysis requires nonempty findings")
    cleaned = []
    recorded = stats["recorded_values"]
    for index, item in enumerate(findings, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Analysis finding {index} must be an object")
        for key in ("claim", "evidence", "implication"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f"Analysis finding {index} requires nonempty {key}")
        for key in ("claim", "evidence", "implication"):
            _check_numbers(item[key], recorded, f"Analysis finding {index}")
        cleaned.append({key: item[key].strip() for key in ("claim", "evidence", "implication")})
    caveats = answer.get("caveats")
    if (not isinstance(caveats, list) or not caveats
            or any(not isinstance(item, str) or not item.strip() for item in caveats)):
        raise ValueError("Analysis requires nonempty caveats")
    for caveat in caveats:
        _check_numbers(caveat, recorded, "Analysis caveat")
    return {
        "stats": stats, "findings": cleaned,
        "caveats": [item.strip() for item in caveats],
        "linked_llm": True, "source": "llm_analysis_over_recorded_stats",
    }