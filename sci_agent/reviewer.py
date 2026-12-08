from pathlib import Path

from .tree import dump
from .writeup import SECTIONS


SCORES = {"Originality": 4, "Quality": 4, "Clarity": 4, "Significance": 4,
          "Overall": 10, "Confidence": 5}


class ReviewerAgent:
    def __init__(self, llm, skills, root):
        self.llm = llm
        self.skills = skills
        self.root = Path(root)

    def review(self, manuscript, papers, results, figures, *, round_number):
        skill = self.skills.load("cold_review", "iclr_peer_review")
        payload = {"paper": manuscript, "papers": papers, "results": results, "figures": figures}
        answer = self.llm.complete("cold_review", skill, payload)
        try:
            validate(answer)
        except ValueError as exc:
            answer = self.llm.complete("cold_review", skill + f"\nCorrect the schema: {exc}", payload)
            validate(answer)
        dump(self.root / "review" / f"review_v{round_number}.json", answer)
        return answer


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
