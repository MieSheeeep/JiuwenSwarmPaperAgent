from pathlib import Path

from .llm import visual_review_skipped
from .tree import dump
from .writeup import SECTIONS


SCORES = {"Originality": 4, "Quality": 4, "Clarity": 4, "Significance": 4,
          "Overall": 10, "Confidence": 5}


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

    def review(self, manuscript, papers, results, figures, *, round_number):
        skill = self.skills.load("cold_review", "iclr_peer_review")
        payload = {"paper": manuscript, "papers": papers, "results": results, "figures": figures}
        if round_number == 1:
            panel = [
                {**self._independent_review(f"cold_review_{name}", f"{skill}\n\n{focus}", payload),
                 "perspective": name}
                for name, focus in PERSPECTIVES.items()
            ]
            answer = self._meta_review(panel)
            review_figures = getattr(self.llm, "review_figures", None)
            answer["visual_review"] = (review_figures(sorted((self.root / "figures").glob("*.png")))
                                       if review_figures else visual_review_skipped())
        else:
            answer = self._independent_review("cold_review", skill, payload)
            answer.update(overall=answer["scores"]["Overall"], weaknesses=answer["Weaknesses"],
                          decision=answer["Decision"])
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
                weaknesses.setdefault(key, item)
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
        meta["decision"] = decision.strip()
        return {
            "panel": panel, "meta": meta, "scores": scores, "overall": meta["mean_overall"],
            "weaknesses": meta["weaknesses"], "decision": meta["decision"],
            "Weaknesses": meta["weaknesses"], "Decision": meta["decision"],
            "Strengths": list(dict.fromkeys(text for item in panel for text in item["Strengths"])),
            "Questions": list(dict.fromkeys(text for item in panel for text in item["Questions"])),
        }


def validate(review):
    scores = review.get("scores")
    if not isinstance(scores, dict) or any(
        type(scores.get(name)) is not int or not 1 <= scores[name] <= upper
        for name, upper in SCORES.items()
    ):
        raise ValueError("Invalid ICLR scores")
    for name in ("Strengths", "Questions"):
        if not isinstance(review.get(name), list) or any(
            not isinstance(value, str) or not value.strip() for value in review[name]
        ):
            raise ValueError(f"{name} must be a list of text entries")
    weaknesses = review.get("Weaknesses")
    if not isinstance(weaknesses, list) or any(
        not isinstance(item, dict) or item.get("section") not in SECTIONS
        or any(not isinstance(item.get(key), str) or not item[key].strip()
               for key in ("issue", "recommendation"))
        for item in weaknesses
    ):
        raise ValueError("Each weakness requires a valid section, issue and recommendation")
    if not isinstance(review.get("Decision"), str) or not review["Decision"].strip():
        raise ValueError("Decision must be nonempty")
