"""Generate, verify and rank three research hypotheses against retrieved literature."""

import math

from pathlib import Path

from .literature import (arxiv_query, enrich_arxiv_papers, load_literature,
                         offline_literature, search_arxiv, to_bibtex)
from .tree import dump


DIMENSIONS = ("Interestingness", "Feasibility", "Novelty")
AGENT_AXES = ("context_engineering", "memory_engine", "self_evolution")


class IdeationAgent:
    def __init__(self, llm, skills, root, min_total_score=18):
        self.llm = llm
        self.skills = skills
        self.root = Path(root)
        self.min_total_score = min_total_score
        if isinstance(min_total_score, bool) or not isinstance(min_total_score, int) or min_total_score < 0:
            raise ValueError("min_total_score must be a nonnegative integer")

    def run(self, topic, *, live=False, literature_file=None):
        skill = self.skills.load("ideation", "ideation_and_novelty")
        source = "file" if literature_file is not None else ("arxiv" if live else "offline_fixture")
        breakdown = self._validate_breakdown(
            self.llm.complete("topic_breakdown", skill,
                              {"topic": topic, "agent_axes": list(AGENT_AXES)}),
            topic)
        dump(self.root / "topic_breakdown.json", breakdown)
        context = {"topic": topic, "source": source, "breakdown": breakdown}
        rounds = []
        papers = {}

        def search(stage, payload):
            answer = self.llm.complete(stage, skill, payload)
            queries = _extract_queries(answer)
            if not queries and "candidate" in payload:
                queries = [payload["candidate"]["title"]]
            expression = arxiv_query(queries)
            entry = {"phase": stage, "queries": queries, "arxiv_query": expression}
            if "candidate" in payload:
                entry["candidate"] = payload["candidate"]["title"]
            rounds.append(entry)
            try:
                if live:
                    entry["attempted_queries"] = []
                    records = search_arxiv(queries, allow_empty=stage == "novelty_search",
                                           attempted_queries=entry["attempted_queries"])
                    if stage == "search_terms":
                        enrich_arxiv_papers(records, self.root / "literature/pdfs")
                    else:
                        for record in records:
                            record["reading_scope"] = "abstract"
                else:
                    records = offline_literature(topic)
            except (RuntimeError, ValueError) as exc:
                entry["error"] = str(exc)
                export()
                raise
            entry["hits"] = [item["cite_key"] for item in records]
            for item in records:
                papers.setdefault(item["arxiv_id"], item)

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
            candidate_queries = [entry for entry in rounds if entry.get("candidate") == candidate["title"]]
            reflection = self.llm.complete("novelty_reflection", skill, {
                **context, "candidate": candidate, "papers": records, "candidate_search": candidate_queries,
            })
            scores = _normalize_scores(reflection.get("scores") or reflection)
            if scores is None:
                raise ValueError("Expected three integer idea scores in 1–10")
            text = reflection.get("novelty_reflection")
            citations = reflection.get("cite_keys")
            if isinstance(citations, list):
                citations = [k.strip() for k in citations if isinstance(k, str) and k.strip() in keys]
            if not isinstance(text, str) or not text.strip():
                raise ValueError("Novelty reflection must include non-empty rationale")
            if keys and not citations:
                retry = self.llm.complete("novelty_reflection", skill + (
                    "\nReturn cite_keys drawn only from the supplied valid keys; do not invent keys."),
                    {**context, "candidate": candidate, "papers": records,
                     "candidate_search": candidate_queries, "cite_keys": sorted(keys)})
                retry_citations = retry.get("cite_keys")
                if isinstance(retry_citations, list):
                    retry_citations = [k.strip() for k in retry_citations
                                       if isinstance(k, str) and k.strip() in keys]
                if not retry_citations:
                    raise ValueError("Novelty reflection must cite at least one valid literature key")
                citations = retry_citations
            candidate.update(scores=scores, novelty_reflection=text, cite_keys=citations)
        candidates.sort(key=lambda item: (sum(item["scores"][key] for key in DIMENSIONS),
                                          item["scores"]["Novelty"]), reverse=True)
        top_score = sum(candidates[0]["scores"][key] for key in DIMENSIONS)
        if top_score < self.min_total_score:
            raise ValueError(
                f"Top candidate total score {top_score} is below the admission threshold "
                f"{self.min_total_score}")
        idea = {**candidates[0], "topic": topic, "literature_source": source,
                "candidates": candidates, "topic_breakdown": breakdown,
                "agent_axis": breakdown["agent_axis"], "agent_link": breakdown["agent_link"]}
        dump(self.root / "idea.json", idea)
        return records, idea

    def _validate_breakdown(self, breakdown, topic):
        required = ("problem", "agent_axis", "agent_link", "subquestions", "variables",
                    "metric", "constraints", "risks", "falsifiable_prediction")
        if not isinstance(breakdown, dict):
            raise ValueError("Topic breakdown must be a JSON object")
        missing = [key for key in required if key not in breakdown]
        if missing:
            raise ValueError("Topic breakdown missing: " + ", ".join(missing))
        axis = str(breakdown["agent_axis"]).strip()
        if axis not in AGENT_AXES:
            raise ValueError("agent_axis must be one of " + ", ".join(AGENT_AXES))
        for key in ("problem", "agent_link", "metric", "falsifiable_prediction"):
            if not isinstance(breakdown[key], str) or not breakdown[key].strip():
                raise ValueError(f"Topic breakdown {key} must be nonempty text")
        for key in ("subquestions", "variables", "constraints", "risks"):
            value = breakdown[key]
            if (not isinstance(value, list) or not value
                    or any(not isinstance(item, str) or not item.strip() for item in value)):
                raise ValueError(f"Topic breakdown {key} must be a nonempty list of text")
        return {**breakdown, "topic": topic}


def _normalize_scores(raw):
    if not isinstance(raw, dict):
        return None
    lower = {str(k).strip().casefold(): v for k, v in raw.items()}
    result = {}
    for key in DIMENSIONS:
        val = lower.get(key.casefold())
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return None
        num = int(round(val))
        if not 1 <= num <= 10:
            return None
        result[key] = num
    return result


def _extract_queries(answer):
    if not isinstance(answer, dict):
        return None
    for key in ("queries", "search_queries", "novelty_queries"):
        value = answer.get(key)
        if isinstance(value, list) and any(isinstance(x, str) and x.strip() for x in value):
            return [x.strip() for x in value if isinstance(x, str) and x.strip()]
    for value in answer.values():
        if isinstance(value, dict):
            nested = _extract_queries(value)
            if nested:
                return nested
        if isinstance(value, list) and any(isinstance(x, str) and x.strip() for x in value):
            return [x.strip() for x in value if isinstance(x, str) and x.strip()]
    return None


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
    min_delta = metric.get("min_delta", 0.0)
    if (isinstance(min_delta, bool) or not isinstance(min_delta, (int, float))
            or not math.isfinite(min_delta) or min_delta < 0):
        raise ValueError("Evaluation metric min_delta must be a nonnegative finite number")
    metric["min_delta"] = float(min_delta)

