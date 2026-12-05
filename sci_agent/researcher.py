"""Turn externally sourced papers into an experimentally testable proposal."""

from pathlib import Path

from .literature import arxiv_query, load_literature, offline_literature, search_arxiv, to_bibtex
from .tree import dump


def _has_text(record, fields):
    return isinstance(record, dict) and all(
        isinstance(record.get(field), str) and record[field].strip() for field in fields
    )


def _review_and_proposal(answer, papers, topic):
    matrix = answer.get("review_matrix")
    keys = {paper["cite_key"] for paper in papers}
    if (not isinstance(matrix, list) or len(matrix) != len(keys)
            or not all(_has_text(row, ("cite_key", "method", "limitation")) for row in matrix)
            or {row["cite_key"] for row in matrix} != keys):
        raise ValueError("The review matrix must cover each supplied citation key exactly once")
    gaps = answer.get("research_gaps")
    if not isinstance(gaps, list) or not gaps or not all(isinstance(gap, str) and gap.strip() for gap in gaps):
        raise ValueError("Expected a nonempty list of research gaps")
    ideas = answer.get("candidate_ideas")
    if (not isinstance(ideas, list) or not 2 <= len(ideas) <= 3
            or not all(_has_text(idea, ("title", "method", "tradeoff")) for idea in ideas)):
        raise ValueError("Expected two or three candidate ideas with titles, methods and tradeoffs")
    proposal = answer.get("proposal")
    if not _has_text(proposal, ("title", "research_question", "hypothesis", "proposed_method")):
        raise ValueError("Expected a proposal with a title, research question, hypothesis and method")
    for field in ("baselines", "ablation_plan"):
        if not isinstance(proposal.get(field), list) or not proposal[field]:
            raise ValueError(f"Expected a nonempty proposal.{field} list")
    if not isinstance(proposal.get("metrics"), (dict, list)) or not proposal["metrics"]:
        raise ValueError("Expected proposal.metrics to define the primary metric and its direction")
    review = {"review_matrix": matrix, "research_gaps": gaps, "candidate_ideas": ideas}
    if _has_text(answer, ("selection_rationale",)):
        review["selection_rationale"] = answer["selection_rationale"]
    return review, {**proposal, "topic": topic}


class Researcher:
    def __init__(self, llm, skills, root):
        self.llm = llm
        self.skills = skills
        self.root = Path(root)

    def run(self, topic, *, live=False, literature_file=None):
        literature = self.root / "literature"
        search = {"topic": topic, "queries": []}
        if literature_file is not None:
            papers = load_literature(literature_file)
            search.update(source="file", input_file=Path(literature_file).name)
        else:
            skill = self.skills.load("search_terms", "literature_and_ideation")
            answer = self.llm.complete("search_terms", skill, {"topic": topic})
            queries = answer.get("queries")
            expression = arxiv_query(queries)
            search.update(queries=queries, source="arxiv" if live else "offline_fixture")
            if live:
                search["arxiv_query"] = expression
                dump(literature / "search.json", search)
                papers = search_arxiv(queries)
            else:
                search["note"] = "Bundled real records with paraphrased abstracts for offline rehearsal."
                papers = offline_literature(topic)

        search["paper_count"] = len(papers)
        dump(literature / "search.json", search)
        dump(literature / "papers.json", papers)
        (self.root / "references.bib").write_text(to_bibtex(papers), encoding="utf-8")
        skill = self.skills.load("research", "literature_and_ideation")
        answer = self.llm.complete("research", skill, {"topic": topic, "papers": papers, "source": search["source"]})
        review, proposal = _review_and_proposal(answer, papers, topic)
        dump(literature / "review_matrix.json", review)
        dump(self.root / "proposal.json", proposal)
        return papers, proposal
