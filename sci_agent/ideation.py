"""Generate, verify and rank three research hypotheses against retrieved literature."""

import math

from pathlib import Path

from .context_budget import contains_cjk, resolve_language, trim_papers
from .literature import (arxiv_query, enrich_arxiv_papers, load_literature,
                         offline_literature, search_arxiv, search_multi_source, to_bibtex)
from .control import brief_payload
from .schema_retry import call_with_schema_retry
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

    def run(self, topic, *, live=False, literature_file=None, brief=None, sources=None,
            papers_per_source=10, pdf_fulltext_limit=3, pdf_excerpt_chars=8000):
        skill = self.skills.load("ideation", "ideation_and_novelty")
        source = "file" if literature_file is not None else ("arxiv" if live else "offline_fixture")
        language = resolve_language(topic, brief)
        user_brief = dict(brief_payload(brief) if brief else {})
        user_brief["language"] = language
        breakdown = call_with_schema_retry(
            self.llm, "topic_breakdown", skill,
            {"topic": topic, "agent_axes": list(AGENT_AXES), "language": language,
             "user_brief": user_brief},
            lambda answer: self._validate_breakdown(answer, topic))
        dump(self.root / "topic_breakdown.json", breakdown)
        enabled_sources = list(sources) if sources else []
        if not enabled_sources and live and contains_cjk(topic):
            # Chinese topics must use the Chinese OpenAlex index, never arXiv alone.
            enabled_sources = ["openalex_zh"]
        context = {"topic": topic, "source": source, "breakdown": breakdown,
                   "language": language, "user_brief": user_brief}
        rounds = []
        papers = {}
        search_meta = {"errors": {}, "attempted_queries": [], "counts": {}}

        def search(stage, payload):
            answer = self.llm.complete(stage, skill, payload)
            query_groups = _extract_query_groups(answer)
            if not query_groups["legacy"]:
                answer = self.llm.complete(
                    stage,
                    skill + "\nReturn a JSON object with a non-empty 'queries_en' array of 3-5 short search queries.",
                    payload,
                )
                query_groups = _extract_query_groups(answer)
            if not query_groups["legacy"]:
                fallback = ([payload["candidate"]["title"]] if "candidate" in payload
                            else [str(payload.get("topic") or topic)])
                query_groups = _split_queries(fallback)
            queries = query_groups["legacy"]
            expression = arxiv_query(query_groups["en"]) if query_groups["en"] else ""
            entry = {"phase": stage, "queries": queries,
                     "queries_en": query_groups["en"], "queries_zh": query_groups["zh"],
                     "arxiv_query": expression}
            if "candidate" in payload:
                entry["candidate"] = payload["candidate"]["title"]
            rounds.append(entry)
            try:
                if live and enabled_sources:
                    records, meta = search_multi_source(
                        query_groups["en"], query_groups["zh"], sources=enabled_sources,
                        limit=papers_per_source)
                    entry["attempted_queries"] = meta["attempted_queries"]
                    entry["sources"] = meta["sources"]
                    entry["errors"] = meta["errors"]
                    entry["counts"] = meta["counts"]
                    search_meta["attempted_queries"].extend(meta["attempted_queries"])
                    search_meta["errors"].update(meta["errors"])
                    for name, count in meta["counts"].items():
                        search_meta["counts"][name] = search_meta["counts"].get(name, 0) + count
                    if stage == "search_terms":
                        arxiv_records = [record for record in records
                                         if record.get("source_db", "arxiv") == "arxiv"
                                         and record.get("arxiv_id")]
                        enrich_arxiv_papers(arxiv_records, self.root / "literature/pdfs",
                                            max_papers=pdf_fulltext_limit,
                                            excerpt_limit=pdf_excerpt_chars)
                    for record in records:
                        record.setdefault("reading_scope", "abstract")
                elif live:
                    entry["attempted_queries"] = []
                    if not query_groups["en"]:
                        # Never send Chinese-only keywords to arXiv; record and continue.
                        entry["error"] = "skipped: no English queries for arXiv"
                        records = []
                    else:
                        records = search_arxiv(query_groups["en"],
                                               limit=papers_per_source,
                                               allow_empty=stage == "novelty_search",
                                               attempted_queries=entry["attempted_queries"])
                        if stage == "search_terms":
                            enrich_arxiv_papers(records, self.root / "literature/pdfs",
                                                max_papers=pdf_fulltext_limit,
                                                excerpt_limit=pdf_excerpt_chars)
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
                papers.setdefault(_paper_key(item), item)

        def export():
            records = list(papers.values())
            dump(self.root / "literature/papers.json", records)
            dump(self.root / "literature/search.json", {
                **context, "rounds": rounds, "paper_count": len(records),
                "literature_sources": enabled_sources or (["arxiv"] if live else []),
                "errors": search_meta["errors"],
                "attempted_queries": search_meta["attempted_queries"],
                "by_source": search_meta["counts"],
            })
            (self.root / "references.bib").write_text(to_bibtex(records), encoding="utf-8")
            return records

        if literature_file is None:
            search("search_terms", context)
        else:
            papers.update((_paper_key(item), item) for item in load_literature(literature_file))
        records = export()
        def _select_prompt_papers(all_records, *, keep_excerpt, excerpt_limit, priority_keys=(), cap=30):
            priority = set(priority_keys or ())
            fulltext = [p for p in all_records if p.get("reading_scope") == "full_text_excerpt"]
            matched = [p for p in all_records if p.get("cite_key") in priority and p not in fulltext]
            rest = [p for p in all_records if p not in fulltext and p not in matched]
            chosen = (fulltext + matched + rest)[:cap]
            return trim_papers(chosen, keep_excerpt=keep_excerpt, excerpt_limit=excerpt_limit)

        candidates = call_with_schema_retry(
            self.llm, "candidate_ideas", skill,
            {**context, "papers": _select_prompt_papers(records, keep_excerpt=True, excerpt_limit=2500, cap=30)},
            _validate_candidates)
        for candidate in candidates:
            _validate_candidate(candidate)
        if len({item["title"].strip().casefold() for item in candidates}) != 3:
            raise ValueError("Candidate titles must be distinct")

        if literature_file is None:
            for candidate in candidates:
                search("novelty_search", {
                    **context, "candidate": candidate,
                    "papers": _select_prompt_papers(records, keep_excerpt=False, excerpt_limit=0, cap=25),
                })
            records = export()
        keys = {item["cite_key"] for item in records}
        for candidate in candidates:
            candidate_queries = [entry for entry in rounds if entry.get("candidate") == candidate["title"]]
            hit_keys = [key for entry in candidate_queries for key in (entry.get("hits") or [])]
            reflection = call_with_schema_retry(
                self.llm, "novelty_reflection", skill,
                {**context, "candidate": candidate,
                 "papers": _select_prompt_papers(records, keep_excerpt=True, excerpt_limit=2000,
                                                 priority_keys=hit_keys, cap=35),
                 "candidate_search": candidate_queries},
                lambda answer: _validate_reflection(answer, keys))
            scores = _normalize_scores(reflection.get("scores") or reflection)
            text = reflection["novelty_reflection"]
            citations = reflection.get("cite_keys") or []
            if isinstance(citations, list):
                citations = [key.strip() for key in citations
                             if isinstance(key, str) and key.strip() in keys]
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


def _validate_candidates(answer):
    candidates = answer.get("candidates") if isinstance(answer, dict) else None
    if not isinstance(candidates, list) or len(candidates) != 3:
        raise ValueError("Ideation requires exactly three candidates")
    for candidate in candidates:
        _validate_candidate(candidate)
    return candidates


def _validate_reflection(answer, keys):
    if not isinstance(answer, dict):
        raise ValueError("Novelty reflection must be a JSON object")
    if _normalize_scores(answer.get("scores") or answer) is None:
        raise ValueError("Expected three integer idea scores in 1-10")
    text = answer.get("novelty_reflection")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Novelty reflection must include nonempty rationale")
    citations = answer.get("cite_keys")
    if isinstance(citations, list):
        citations = [key.strip() for key in citations if isinstance(key, str) and key.strip() in keys]
    if keys and not citations:
        raise ValueError("Novelty reflection must cite at least one valid literature key from: "
                         + ", ".join(sorted(keys)[:12]))
    return answer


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


def _split_queries(queries):
    """Split legacy flat query lists into English and Chinese groups."""
    english, chinese = [], []
    for query in queries or []:
        if not isinstance(query, str) or not query.strip():
            continue
        target = chinese if contains_cjk(query) else english
        target.append(query.strip())
    legacy = [query.strip() for query in queries or []
              if isinstance(query, str) and query.strip()]
    return {"en": english, "zh": chinese, "legacy": legacy}


def _extract_queries(answer):
    """Backward-compatible flat query extraction."""
    groups = _extract_query_groups(answer)
    return groups["legacy"] or None


def _extract_query_groups(answer):
    """Extract bilingual query groups, accepting the legacy queries field."""
    if not isinstance(answer, dict):
        return {"en": [], "zh": [], "legacy": []}
    for key in ("queries_en", "queries_zh"):
        value = answer.get(key)
        if isinstance(value, list):
            answer = {**answer, key: [x.strip() for x in value
                                      if isinstance(x, str) and x.strip()]}
    if answer.get("queries_en") or answer.get("queries_zh"):
        english = answer.get("queries_en") if isinstance(answer.get("queries_en"), list) else []
        chinese = answer.get("queries_zh") if isinstance(answer.get("queries_zh"), list) else []
        return {"en": english, "zh": chinese, "legacy": [*english, *chinese]}
    legacy = _extract_queries_flat(answer)
    return _split_queries(legacy or [])


def _extract_queries_flat(answer):
    if not isinstance(answer, dict):
        return None
    lower_map = {str(k).strip().casefold(): v for k, v in answer.items()}
    for key in ("queries", "search_queries", "novelty_queries", "search_terms",
                "terms", "keywords", "english_queries", "chinese_queries"):
        value = lower_map.get(key)
        if isinstance(value, list):
            extracted = []
            for item in value:
                if isinstance(item, str) and item.strip():
                    extracted.append(item.strip())
                elif isinstance(item, dict):
                    text = item.get("query") or item.get("term") or item.get("text")
                    if isinstance(text, str) and text.strip():
                        extracted.append(text.strip())
            if extracted:
                return extracted
    for value in answer.values():
        if isinstance(value, dict):
            nested = _extract_queries_flat(value)
            if nested:
                return nested
    return None


def _paper_key(paper):
    return (paper.get("paper_id") or paper.get("arxiv_id")
            or paper.get("cite_key") or paper.get("title"))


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

