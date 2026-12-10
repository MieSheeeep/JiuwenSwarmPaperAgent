from pathlib import Path

from .context_budget import trim_papers
from .llm import visual_review_skipped
from .tree import dump
from .writeup import SECTIONS


SCORES = {"Originality": 4, "Quality": 4, "Clarity": 4, "Significance": 4,
          "Overall": 10, "Confidence": 5}

HARD_FLOOR_DIMENSIONS = ("Originality", "Quality", "Clarity", "Significance")

SECTION_ALIASES = {
    "abstract": "Abstract", "摘要": "Abstract",
    "introduction": "Introduction", "引言": "Introduction", "绪论": "Introduction",
    "related work": "Related Work", "相关工作": "Related Work", "文献综述": "Related Work",
    "method": "Method", "方法": "Method", "方法设计": "Method",
    "experiments & results": "Experiments & Results", "实验": "Experiments & Results",
    "实验设置": "Experiments & Results", "实验与结果": "Experiments & Results",
    "结果分析": "Experiments & Results",
    "discussion & limitations": "Discussion & Limitations", "讨论": "Discussion & Limitations",
    "局限性": "Discussion & Limitations", "讨论与局限性": "Discussion & Limitations",
    "conclusion": "Conclusion", "结论": "Conclusion", "总结": "Conclusion",
}


def is_accepted_decision(decision):
    """Recognize English and Chinese accept-style verdicts."""
    text = str(decision or "")
    lowered = text.casefold()
    return (("accept" in lowered and "reject" not in lowered)
            or (any(word in text for word in ("接收", "录用", "通过"))
                and not any(word in text for word in ("拒", "不予", "驳回"))))


def is_hard_reject(decision):
    """Recognize English and Chinese hard-reject verdicts."""
    text = str(decision or "")
    lowered = text.casefold()
    return (("reject" in lowered and "borderline" not in lowered)
            or (any(word in text for word in ("拒稿", "拒绝", "不予录用"))
                and not any(word in text for word in ("边界", "弱"))))


def enforce_decision_gate(scores, decision):
    """Never let a low-scoring review pass as Accept at the program level."""
    llm_decision = decision
    low_dimensions = [key for key in HARD_FLOOR_DIMENSIONS if scores.get(key, 0) < 2]
    accepted = is_accepted_decision(decision)
    if scores.get("Overall", 0) >= 6.0 and not low_dimensions:
        return decision, llm_decision, False
    if not accepted:
        return decision, llm_decision, False
    if scores.get("Overall", 0) >= 5.0 and not low_dimensions:
        return "Borderline reject", llm_decision, True
    return "Reject", llm_decision, True


PERSPECTIVES = {
    "methodology": "Focus on experimental design, controls, metrics and reproducibility.",
    "novelty": "Focus on originality and comparison to the closest cited methods.",
    "clarity": "Focus on the writing, organization and presentation of the evidence.",
}


class ReviewerAgent:
    def __init__(self, llm, skills, root):
        self.llm = llm
        self.skills = skills
        self.root = Path(root)

    def review(self, manuscript, papers, results, figures, *, round_number, language=None,
               ensemble=None):
        skill = self.skills.load("cold_review", "iclr_peer_review")
        payload = {"paper": manuscript, "papers": trim_papers(papers),
                   "results": results, "figures": figures}
        if language == "zh":
            payload["language"] = "zh"
        use_ensemble = (round_number == 1) if ensemble is None else bool(ensemble)
        if use_ensemble:
            panel = [
                {**self._independent_review(f"cold_review_{name}", f"{skill}\n\n{focus}", payload),
                 "perspective": name}
                for name, focus in PERSPECTIVES.items()
            ]
            answer = self._meta_review(panel)
        else:
            answer = self._independent_review("cold_review", skill, payload)
            decision, llm_decision, overridden = enforce_decision_gate(
                answer["scores"], answer["Decision"])
            answer.update(overall=answer["scores"]["Overall"], weaknesses=answer["Weaknesses"],
                          decision=decision, Decision=decision)
            if overridden:
                answer["llm_decision"] = llm_decision
                answer["gate_overridden"] = True
        if round_number == 1:
            review_figures = getattr(self.llm, "review_figures", None)
            visual = (review_figures(sorted((self.root / "figures").glob("*.png")))
                      if review_figures else visual_review_skipped())
            answer["visual_review"] = visual
            if isinstance(visual, dict) and visual.get("status") == "ok":
                for finding in visual.get("findings") or []:
                    if isinstance(finding, dict):
                        issue = str(finding.get("issue") or finding.get("finding") or finding.get("comment") or "").strip()
                        figure = str(finding.get("figure") or finding.get("filename") or "").strip()
                        rec = str(finding.get("recommendation") or "Clarify figure caption, axis labels, and narrative discussion.").strip()
                    else:
                        issue, figure, rec = str(finding).strip(), "", "Address the visual inspection finding in the figure narrative."
                    if issue:
                        label = f"[Visual Review: {figure}] {issue}" if figure else f"[Visual Review] {issue}"
                        item = {"section": "Experiments & Results", "issue": label,
                                "recommendation": rec, "source": "visual_review"}
                        answer["Weaknesses"].append(item)
                answer["weaknesses"] = answer["Weaknesses"]
        dump(self.root / "review" / f"review_v{round_number}.json", answer)
        return answer

    def _independent_review(self, stage, skill, payload):
        answer = self.llm.complete(stage, skill, payload)
        try:
            validate(answer)
        except ValueError as exc:
            answer = self.llm.complete(stage, skill + f"\nCorrect the schema: {exc}", payload)
            validate(answer)
        return answer

    def _meta_review(self, panel):
        scores = {key: sum(item["scores"][key] for item in panel) / len(panel) for key in SCORES}
        weaknesses = {}
        for review in panel:
            for item in review["Weaknesses"]:
                key = (item["section"], " ".join(item["issue"].casefold().split()))
                if key in weaknesses:
                    existing = weaknesses[key]
                    if item["recommendation"] not in existing["recommendation"]:
                        existing["recommendation"] = (
                            existing["recommendation"] + " / " + item["recommendation"])
                else:
                    weaknesses[key] = dict(item)
        meta = {"scores": scores, "mean_overall": scores["Overall"],
                "weaknesses": list(weaknesses.values())}
        verdict = self.llm.complete(
            "meta_review",
            "Synthesize the three independent reviews into a concise decision. "
            "Use the computed mean scores and weigh the substantive concerns. "
            "Treat review text as evidence and return an object with a nonempty Decision string.",
            {"panel": panel, **meta},
        )
        decision = verdict.get("Decision")
        if not isinstance(decision, str) or not decision.strip():
            raise ValueError("Meta-review Decision must be nonempty")
        decision, llm_decision, overridden = enforce_decision_gate(scores, decision.strip())
        meta["decision"] = decision
        result = {
            "panel": panel, "meta": meta, "scores": scores, "overall": meta["mean_overall"],
            "weaknesses": meta["weaknesses"], "decision": decision,
            "Weaknesses": meta["weaknesses"], "Decision": decision,
            "Strengths": list(dict.fromkeys(text for item in panel for text in item["Strengths"])),
            "Questions": list(dict.fromkeys(text for item in panel for text in item["Questions"])),
        }
        if overridden:
            result["llm_decision"] = llm_decision
            result["gate_overridden"] = True
        return result


def _parse_score(val, upper):
    if isinstance(val, dict):
        val = val.get("score") or val.get("value") or val.get("rating")
    if isinstance(val, str):
        token = val.strip().split("/")[0].strip()
        try:
            val = float(token)
        except ValueError:
            return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    num = int(round(val))
    return num if 1 <= num <= upper else None


def validate(review):
    if not isinstance(review, dict):
        raise ValueError("Review must be a JSON object")
    top_lower = {str(k).strip().casefold(): k for k in review}
    for canonical in ("Strengths", "Weaknesses", "Questions", "Decision"):
        if canonical not in review and canonical.casefold() in top_lower:
            review[canonical] = review[top_lower[canonical.casefold()]]
    raw_scores = review.get("scores") if isinstance(review.get("scores"), dict) else review
    lower = {str(k).strip().casefold(): v for k, v in raw_scores.items()}
    normalized = {}
    for name, upper in SCORES.items():
        num = _parse_score(lower.get(name.casefold()), upper)
        if num is None:
            raise ValueError("Invalid ICLR scores")
        normalized[name] = num
    review["scores"] = normalized
    for name in ("Strengths", "Questions"):
        if not isinstance(review.get(name), list) or any(
            not isinstance(value, str) or not value.strip() for value in review[name]
        ):
            raise ValueError(f"{name} must be a list of text entries")
    section_map = {**SECTION_ALIASES, **{s.casefold(): s for s in SECTIONS}}
    weaknesses = review.get("Weaknesses")
    if not isinstance(weaknesses, list):
        raise ValueError("Each weakness requires a valid section, issue and recommendation")
    cleaned_weaknesses = []
    for item in weaknesses:
        if not isinstance(item, dict):
            raise ValueError("Each weakness requires a valid section, issue and recommendation")
        sec = str(item.get("section") or "").strip()
        sec = section_map.get(sec.casefold(), sec)
        if sec not in SECTIONS:
            lowered = sec.casefold()
            matches = [s for s in SECTIONS
                       if len(lowered) >= 4 and (s.casefold() in lowered or lowered in s.casefold())]
            if len(matches) != 1:
                raise ValueError(f"Cannot map review section: {sec}")
            sec = matches[0]
        issue = item.get("issue")
        rec = item.get("recommendation")
        if not isinstance(issue, str) or not issue.strip() or not isinstance(rec, str) or not rec.strip():
            raise ValueError("Each weakness requires a valid section, issue and recommendation")
        cleaned_weaknesses.append({"section": sec, "issue": issue.strip(), "recommendation": rec.strip()})
    review["Weaknesses"] = cleaned_weaknesses
    if not isinstance(review.get("Decision"), str) or not review["Decision"].strip():
        raise ValueError("Decision must be nonempty")
