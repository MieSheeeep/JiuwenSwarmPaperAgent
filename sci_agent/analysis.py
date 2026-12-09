"""Summarize experiment results and bind every analysis claim to recorded numbers."""

import re
from pathlib import Path

from .tree import dump

FIGURE_PATTERN = re.compile(r"-?\d+\.\d+")


def summarize(results):
    """Compute deterministic statistics from the recorded result tables."""
    if not isinstance(results, dict) or not isinstance(results.get("primary_metric"), dict):
        raise ValueError("Result analysis requires a primary_metric")
    primary = results["primary_metric"]
    main_rows = results.get("main_table") or []
    ablation_rows = results.get("ablation_table") or []
    if not main_rows:
        raise ValueError("Result analysis requires a main table")
    proposed = max(main_rows, key=lambda row: float(row.get("Recall", 0.0)))
    baselines = [row for row in main_rows if row is not proposed]
    if not baselines:
        raise ValueError("Result analysis requires at least one baseline row")
    best_baseline = max(baselines, key=lambda row: float(row.get("Recall", 0.0)))
    proposed_recall = float(proposed["Recall"])
    baseline_recall = float(best_baseline["Recall"])
    absolute_gain = proposed_recall - baseline_recall
    relative_gain = absolute_gain / baseline_recall if baseline_recall else 0.0
    ablation_gaps = {}
    for row in ablation_rows:
        label = str(row.get("Method", "")).strip()
        if not label or label.casefold() == "proposed":
            continue
        ablation_gaps[label] = proposed_recall - float(row.get("Recall", 0.0))
    protocol = results.get("protocol") or {}
    noisy = float(proposed.get("Noisy", 0.0))
    clean = float(proposed.get("Clean", 0.0))
    stats = {
        "primary_metric": primary,
        "proposed": {"method": str(proposed.get("Method", "")),
                     "recall": proposed_recall, "se": float(proposed.get("SE", 0.0)),
                     "noisy": noisy, "clean": clean},
        "best_baseline": {"method": str(best_baseline.get("Method", "")),
                          "recall": baseline_recall, "se": float(best_baseline.get("SE", 0.0))},
        "absolute_gain": absolute_gain,
        "relative_gain": relative_gain,
        "ablation_gaps": ablation_gaps,
        "noise_gap": clean - noisy,
        "trials": protocol.get("trials"),
        "budget": protocol.get("budget"),
    }
    stats["recorded_values"] = sorted({
        proposed_recall, baseline_recall, absolute_gain, relative_gain, stats["noise_gap"],
        *ablation_gaps.values(),
    })
    return stats


def analyze_results(llm, skills, root, idea, method_spec, results):
    """Ask the model to interpret the recorded statistics, then verify its numbers."""
    stats = summarize(results)
    skill = skills.load("analysis", "iclr_writeup")
    answer = llm.complete("analysis", skill, {
        "idea": idea, "method_spec": method_spec, "stats": stats, "results": results,
    })
    report = validate_analysis(answer, stats)
    dump(Path(root) / "analysis.json", report)
    return report


def _matches_recorded(value, recorded):
    for number in recorded:
        if abs(value - number) <= max(5e-4, abs(number) * 1e-3):
            return True
    return False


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
        for token in FIGURE_PATTERN.findall(item["evidence"]):
            if not _matches_recorded(float(token), recorded):
                raise ValueError(f"Analysis finding {index} cites an unrecorded number: {token}")
        cleaned.append({key: item[key].strip() for key in ("claim", "evidence", "implication")})
    caveats = answer.get("caveats")
    if (not isinstance(caveats, list) or not caveats
            or any(not isinstance(item, str) or not item.strip() for item in caveats)):
        raise ValueError("Analysis requires nonempty caveats")
    return {
        "stats": stats, "findings": cleaned,
        "caveats": [item.strip() for item in caveats],
        "linked_llm": True, "source": "llm_analysis_over_recorded_stats",
    }