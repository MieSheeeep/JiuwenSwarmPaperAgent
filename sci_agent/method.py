"""Design an executable method specification before any experiment code is written."""

from pathlib import Path

from .context_budget import trim_idea, trim_papers
from .schema_retry import call_with_schema_retry
from .tree import dump

REQUIRED_STEPS = 3
REQUIRED_FIELDS = ("name", "operation", "description", "inputs", "outputs")


def design_method(llm, skills, root, idea, papers, literature_review=None, user_brief=None):
    """Ask the model for a method spec and validate every downstream binding."""
    skill = skills.load("method_design", "method_design")
    spec = call_with_schema_retry(
        llm, "method_design", skill,
        {"idea": trim_idea(idea), "papers": trim_papers(papers),
         "literature_review": literature_review, "user_brief": user_brief or {}},
        lambda answer: validate_spec(answer, idea))
    dump(Path(root) / "method_spec.json", spec)
    return spec


def validate_spec(spec, idea):
    if not isinstance(spec, dict):
        raise ValueError("Method spec must be a JSON object")
    steps = spec.get("steps")
    if not isinstance(steps, list) or len(steps) < REQUIRED_STEPS:
        raise ValueError(f"Method spec requires at least {REQUIRED_STEPS} steps")
    cleaned_steps = []
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise ValueError(f"Method step {index} must be an object")
        for key in ("name", "operation", "description"):
            if not isinstance(step.get(key), str) or not step[key].strip():
                raise ValueError(f"Method step {index} requires nonempty {key}")
        for key in ("inputs", "outputs"):
            value = step.get(key)
            if (not isinstance(value, list) or not value
                    or any(not isinstance(item, str) or not item.strip() for item in value)):
                raise ValueError(f"Method step {index} requires nonempty {key}")
        cleaned_steps.append({
            "name": step["name"].strip(), "operation": step["operation"].strip(),
            "description": step["description"].strip(),
            "inputs": [item.strip() for item in step["inputs"]],
            "outputs": [item.strip() for item in step["outputs"]],
        })
    hyperparameters = spec.get("hyperparameters")
    if not isinstance(hyperparameters, dict) or not hyperparameters:
        raise ValueError("Method spec requires nonempty hyperparameters")
    complexity = spec.get("complexity")
    if not isinstance(complexity, str) or not complexity.strip():
        raise ValueError("Method spec requires a complexity statement")
    baseline_map = spec.get("baseline_map")
    if not isinstance(baseline_map, dict):
        raise ValueError("Method spec requires a baseline_map")
    missing_baselines = [name for name in idea["baselines"] if name not in baseline_map]
    if missing_baselines:
        raise ValueError("Method spec misses baselines: " + ", ".join(missing_baselines))
    ablation_map = spec.get("ablation_map")
    if not isinstance(ablation_map, dict):
        raise ValueError("Method spec requires an ablation_map")
    missing_ablations = [name for name in idea["ablation_plan"] if name not in ablation_map]
    if missing_ablations:
        raise ValueError("Method spec misses ablations: " + ", ".join(missing_ablations))
    predictions = spec.get("predictions")
    if (not isinstance(predictions, list) or not predictions
            or any(not isinstance(item, str) or not item.strip() for item in predictions)):
        raise ValueError("Method spec requires nonempty falsifiable predictions")
    return {
        "steps": cleaned_steps, "hyperparameters": hyperparameters,
        "complexity": complexity.strip(), "baseline_map": baseline_map,
        "ablation_map": ablation_map,
        "predictions": [item.strip() for item in predictions],
    }