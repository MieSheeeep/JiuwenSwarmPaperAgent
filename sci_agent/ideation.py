"""Generate, verify and rank three research hypotheses against retrieved literature."""

from pathlib import Path

from .literature import arxiv_query, load_literature, offline_literature, search_arxiv, to_bibtex
from .tree import dump


DIMENSIONS = ("Interestingness", "Feasibility", "Novelty")


class IdeationAgent:
    def __init__(self, llm, skills, root):
        self.llm = llm
        self.skills = skills
        self.root = Path(root)

    def run(self, topic, *, live=False, literature_file=None):
        skill = self.skills.load("ideation", "ideation_and_novelty")
        source = "file" if literature_file is not None else ("arxiv" if live else "offline_fixture")
        context = {"topic": topic, "source": source}
        rounds = []
        papers = {}

        def search(stage, payload):
            queries = self.llm.complete(stage, skill, payload).get("queries")
            expression = arxiv_query(queries)
            records = search_arxiv(queries) if live else offline_literature(topic)
            rounds.append({"queries": queries, "arxiv_query": expression,
                           "hits": [item["cite_key"] for item in records]})
            papers.update((item["arxiv_id"], item) for item in records)

        def export():
            records = list(papers.values())
            dump(self.root / "literature/papers.json", records)
            dump(self.root / "literature/search.json", {
                **context, "rounds": rounds, "paper_count": len(records),
            })
            (self.root / "references.bib").write_text(to_bibtex(records), encoding="utf-8")
            return records

        if literature_file is None:
            search("search_terms", context)
        else:
            papers.update((item["arxiv_id"], item) for item in load_literature(literature_file))
        records = export()
        candidates = self.llm.complete("candidate_ideas", skill, {**context, "papers": records}).get("candidates")
        if not isinstance(candidates, list) or len(candidates) != 3:
            raise ValueError("Ideation requires exactly three candidates")
        for candidate in candidates:
            _validate_candidate(candidate)
        if len({item["title"].strip().casefold() for item in candidates}) != 3:
            raise ValueError("Candidate titles must be distinct")

        if literature_file is None:
            for candidate in candidates:
                search("novelty_search", {**context, "candidate": candidate, "papers": records})
            records = export()
        keys = {item["cite_key"] for item in records}
        for candidate in candidates:
            reflection = self.llm.complete("novelty_reflection", skill, {
                **context, "candidate": candidate, "papers": records,
            })
            scores = reflection.get("scores")
            if not isinstance(scores, dict) or any(type(scores.get(key)) is not int
                                                   or not 1 <= scores[key] <= 10 for key in DIMENSIONS):
                raise ValueError("Expected three integer idea scores in 1–10")
            text = reflection.get("novelty_reflection")
            citations = reflection.get("cite_keys")
            if (not isinstance(text, str) or not text.strip() or not isinstance(citations, list)
                    or any(not isinstance(key, str) or key not in keys for key in citations)
                    or (keys and not citations)):
                raise ValueError("Novelty reflection must reference retrieved literature")
            candidate.update(scores=scores, novelty_reflection=text, cite_keys=citations)
        candidates.sort(key=lambda item: (sum(item["scores"][key] for key in DIMENSIONS),
                                          item["scores"]["Novelty"]), reverse=True)
        idea = {**candidates[0], "topic": topic, "literature_source": source, "candidates": candidates}
        dump(self.root / "idea.json", idea)
        return records, idea


def _validate_candidate(candidate):
    if not isinstance(candidate, dict) or any(
        not isinstance(candidate.get(key), str) or not candidate[key].strip()
        for key in ("title", "problem", "hypothesis", "method_design")
    ):
        raise ValueError("Candidate requires title, problem, hypothesis and method_design")
    for key in ("baselines", "ablation_plan"):
        if not isinstance(candidate.get(key), list) or not candidate[key] or any(
            not isinstance(text, str) or not text.strip() for text in candidate[key]
        ):
            raise ValueError(f"Candidate requires a nonempty {key} list")
    metric = candidate.get("evaluation_metric")
    if (not isinstance(metric, dict) or metric.get("direction") not in ("min", "max")
            or any(not isinstance(metric.get(key), str) or not metric[key].strip()
                   for key in ("name", "benchmark"))):
        raise ValueError("Evaluation metric requires name, min/max direction and benchmark")
