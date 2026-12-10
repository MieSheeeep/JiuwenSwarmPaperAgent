"""Token-budget helpers that trim downstream prompts without losing evidence."""

CJK_START, CJK_END = "\u3400", "\u9fff"


def contains_cjk(text):
    """Return True when the text contains Han characters."""
    return any(CJK_START <= character <= CJK_END for character in str(text or ""))


def resolve_language(topic, brief=None):
    """Resolve the manuscript language from the brief, falling back to the topic."""
    value = str((brief or {}).get("language") or "").strip().lower()
    if value in {"zh", "en"}:
        return value
    return "zh" if contains_cjk(topic) else "en"


def trim_idea(idea):
    """Keep only the selected proposal and its cross-stage binding fields."""
    if not isinstance(idea, dict):
        return {}
    keep = ("title", "problem", "hypothesis", "method_design", "baselines", "ablation_plan",
            "evaluation_metric", "scores", "novelty_reflection", "cite_keys", "topic",
            "literature_source", "topic_breakdown", "agent_axis", "agent_link")
    return {key: idea[key] for key in keep if key in idea}


def trim_papers(papers, *, keep_excerpt=False, excerpt_limit=1200):
    """Copy paper records, dropping or truncating full-text excerpts as requested."""
    trimmed = []
    for paper in papers or []:
        if not isinstance(paper, dict):
            continue
        item = dict(paper)
        if not keep_excerpt:
            item.pop("full_text_excerpt", None)
        elif excerpt_limit and isinstance(item.get("full_text_excerpt"), str):
            item["full_text_excerpt"] = item["full_text_excerpt"][:excerpt_limit]
        trimmed.append(item)
    return trimmed


def trim_nodes(nodes):
    """Keep only the compact tree state needed to choose the next experiment."""
    keep = ("node_id", "parent_id", "action", "status", "primary_metric", "rationale")
    return [{key: node[key] for key in keep if key in node} for node in nodes or []]


def trim_stderr(text, limit=4000):
    """Keep the tail of a traceback where the actionable failure usually sits."""
    text = text if isinstance(text, str) else ""
    return text[-limit:] if limit > 0 else text