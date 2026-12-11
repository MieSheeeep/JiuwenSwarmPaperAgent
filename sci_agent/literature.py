"""Retrieve arXiv metadata and preserve the evidence used in a run."""

import json
import re
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from .schema_retry import call_with_schema_retry
from .tree import dump


ARXIV_API = "https://export.arxiv.org/api/query"
OPENALEX_API = "https://api.openalex.org/works"
OPENALEX_UA = "JiuwenSwarmAgent/2.0 (mailto:research@local.invalid)"
ATOM = {"a": "http://www.w3.org/2005/Atom"}
ID_PATTERN = re.compile(r"(?P<base>\d{4}\.\d{4,5}|[a-z][a-z\d.-]*/\d{7})(?:v[1-9]\d*)?")
KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
TERM_PATTERN = re.compile(r"[^\W_]+(?:[-'’][^\W_]+)*")
SEARCH_STOPWORDS = set(
    "a about all an and are as at by for from how in is not of on or the this to using with".split()
)
PDF_MAX_BYTES = 25 * 1024 * 1024
EXCERPT_LIMIT = 8000
FIXTURE = Path(__file__).with_name("offline_papers.json")
_request_lock = Lock()
_next_request = 0.0


def _text(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def _arxiv_id(value):
    value = _text(value)
    match = ID_PATTERN.fullmatch(value)
    if not match:
        raise ValueError(f"Invalid arXiv identifier: {value!r}")
    return match["base"]


def _paper(record):
    """Validate records from arXiv Atom, OpenAlex, local files and fixtures."""
    if not isinstance(record, dict):
        raise ValueError("Each literature record must be an object")
    source = _text(record.get("source_db"))
    if source and source != "arxiv":
        return _non_arxiv_paper(record, source)
    identifier = _text(record.get("arxiv_id"))
    base_id = _arxiv_id(identifier)
    title, abstract = _text(record.get("title")), _text(record.get("abstract"))
    authors = record.get("authors")
    if not title or not abstract or not isinstance(authors, list) or not authors:
        raise ValueError(f"Missing title, abstract or authors for arXiv:{base_id}")
    authors = [_text(author) for author in authors]
    if not all(authors):
        raise ValueError(f"Invalid author name for arXiv:{base_id}")
    year = record.get("year")
    if isinstance(year, str) and re.fullmatch(r"[0-9]{4}", year):
        year = int(year)
    if type(year) is not int or not 1000 <= year <= 9999:
        raise ValueError(f"Invalid publication year for arXiv:{base_id}")
    key = record.get("cite_key", "arxiv" + re.sub(r"[^a-zA-Z0-9]", "_", base_id))
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise ValueError(f"Invalid citation key for arXiv:{base_id}")
    if url := _text(record.get("url")):
        parts = urlsplit(url)
        url_id = parts.path.removeprefix("/abs/")
        if (parts.scheme not in {"http", "https"}
                or parts.netloc not in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}
                or not parts.path.startswith("/abs/") or _arxiv_id(url_id) != base_id):
            raise ValueError(f"Invalid arXiv abstract URL for arXiv:{base_id}")
        identifier = url_id
    return {"arxiv_id": base_id, "title": title, "authors": authors, "year": year,
            "abstract": abstract, "url": f"https://arxiv.org/abs/{identifier}", "cite_key": key}


def _non_arxiv_paper(record, source):
    title, venue = _text(record.get("title")), _text(record.get("venue"))
    authors = record.get("authors")
    if not title or not isinstance(authors, list) or not authors:
        raise ValueError("Non-arXiv records require a title and authors")
    authors = [_text(author) for author in authors]
    if not all(authors):
        raise ValueError("Non-arXiv records require nonempty author names")
    year = record.get("year")
    if isinstance(year, str) and re.fullmatch(r"[0-9]{4}", year):
        year = int(year)
    if type(year) is not int or not 1000 <= year <= 9999:
        raise ValueError("Non-arXiv records require a four-digit year")
    key = _text(record.get("cite_key"))
    if not key or not KEY_PATTERN.fullmatch(key):
        raise ValueError("Non-arXiv records require an ASCII BibTeX cite_key")
    doi = _text(record.get("doi"))
    arxiv_id = _text(record.get("arxiv_id"))
    openalex = _text(record.get("paper_id"))
    if doi:
        paper_id = "doi:" + doi.casefold()
    elif arxiv_id:
        paper_id = "arxiv:" + arxiv_id
    elif openalex.startswith("openalex:"):
        paper_id = openalex
    elif openalex:
        paper_id = "openalex:" + openalex
    else:
        paper_id = "local:" + key
    url = _text(record.get("url"))
    if url and urlsplit(url).scheme not in {"http", "https"}:
        raise ValueError("Non-arXiv records require a valid http(s) URL or an empty URL")
    abstract = _text(record.get("abstract")) or f"{title}. {venue or 'Academic source'}."
    return {"arxiv_id": arxiv_id, "title": title, "authors": authors, "year": year,
            "abstract": abstract, "url": url, "cite_key": key, "source_db": source,
            "paper_id": paper_id, "doi": doi, "venue": venue,
            "cited_by_count": int(record.get("cited_by_count") or 0),
            "language": _text(record.get("language")) or ("zh" if source.endswith("zh") else "en"),
            "reading_scope": _text(record.get("reading_scope")) or "abstract"}


def _unique(records):
    papers, identifiers, keys = [], set(), set()
    for record in records:
        paper = _paper(record)
        dedupe = paper.get("paper_id") or paper.get("arxiv_id")
        if dedupe in identifiers:
            continue
        if paper["cite_key"].casefold() in keys:
            raise ValueError(f"Duplicate citation key: {paper['cite_key']}")
        papers.append(paper)
        identifiers.add(dedupe)
        keys.add(paper["cite_key"].casefold())
    return papers


def parse_atom(xml):
    """Parse a namespaced arXiv Atom response in the API's ranked order."""
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise ValueError(f"Invalid arXiv Atom XML: {exc}") from exc
    if root.tag != f"{{{ATOM['a']}}}feed":
        raise ValueError("Expected an arXiv Atom feed")
    records = []
    for entry in root.findall("a:entry", ATOM):
        url = _text(entry.findtext("a:id", namespaces=ATOM))
        if urlsplit(url).path.startswith("/api/errors"):
            message = _text(entry.findtext("a:summary", namespaces=ATOM))
            raise ValueError(f"arXiv API error: {message or url}")
        records.append({
            "arxiv_id": urlsplit(url).path.removeprefix("/abs/"),
            "url": url,
            "title": entry.findtext("a:title", namespaces=ATOM),
            "year": (entry.findtext("a:published", namespaces=ATOM) or "")[:4],
            "abstract": entry.findtext("a:summary", namespaces=ATOM),
            "authors": [name.text for name in entry.findall("a:author/a:name", ATOM)],
        })
    return _unique(records)


def _keyword_groups(queries):
    if not isinstance(queries, list) or not queries:
        raise ValueError("Expected at least one literature search query")
    groups = []
    for query in queries[:4]:
        if not isinstance(query, str) or not 1 <= len(query) <= 240:
            raise ValueError("Each literature query must be a short concept group")
        words = re.findall(r"[^\W_]+", query.casefold())
        keywords = tuple(dict.fromkeys(word for word in words if word not in SEARCH_STOPWORDS))
        if keywords:
            groups.append(keywords)
    if not groups:
        raise ValueError("Literature queries contain no search terms")
    return groups


def _expression(groups, width):
    clauses = []
    for group in groups:
        terms = [f"all:{word}" for word in group[:width]]
        clauses.append(f"({' AND '.join(terms)})" if len(terms) > 1 else terms[0])
    return " OR ".join(dict.fromkeys(clauses))


def arxiv_query(queries):
    """Compile keyword groups to conjunctive clauses in one ranked search."""
    return _expression(_keyword_groups(queries), 4)


def search_arxiv(queries, *, limit=10, timeout=20, allow_empty=False, attempted_queries=None):
    """Retry empty searches with fewer required terms while preserving real results."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 8 <= limit <= 25:
        raise ValueError("The literature result limit must be between 8 and 25")
    groups = _keyword_groups(queries)
    individual_terms = [(word,) for group in groups for word in group]
    expressions = (_expression(groups, 4), _expression(groups, 2), _expression(individual_terms, 1))
    for expression in dict.fromkeys(expressions):
        if attempted_queries is not None:
            attempted_queries.append(expression)
        if papers := _fetch_arxiv(expression, limit, timeout):
            return papers[:limit]
    if not allow_empty:
        raise RuntimeError("arXiv returned no papers after broadening the search queries")
    return []


def _is_cjk(character):
    """True for Han, Kana, Hangul and CJK/full-width punctuation."""
    return ("\u3000" <= character <= "\u303f" or "\u3040" <= character <= "\u30ff"
            or "\u3400" <= character <= "\u4dbf" or "\u4e00" <= character <= "\u9fff"
            or "\uac00" <= character <= "\ud7af" or "\uff00" <= character <= "\uffef")


def _has_cjk(text):
    return any(_is_cjk(character) for character in str(text or ""))


def _reconstruct_abstract(inverted_index):
    """Rebuild OpenAlex abstract text; CJK tokens are joined without extra spaces."""
    if not isinstance(inverted_index, dict):
        return ""
    positions = []
    for word, indexes in inverted_index.items():
        if isinstance(indexes, list):
            for position in indexes:
                if isinstance(position, int):
                    positions.append((position, str(word)))
    positions.sort()
    parts = []
    for _, word in positions:
        if not word:
            continue
        if not parts:
            parts.append(word)
            continue
        previous = parts[-1]
        # Join without a space whenever either side is CJK: Chinese abstracts are
        # tokenized word-by-word by OpenAlex and must not be split by ASCII spaces.
        if (_is_cjk(previous[-1]) or _is_cjk(word[0])):
            parts.append(word)
        elif word[0] in ",.;:!?)]}，。；：！？、）】":
            parts.append(word)
        else:
            parts.append(" " + word)
    return "".join(parts)


def _openalex_records(payload, language):
    records = []
    for item in (payload.get("results") if isinstance(payload, dict) else None) or []:
        openalex_id = str(item.get("id") or "").rsplit("/", 1)[-1]
        doi = str(item.get("doi") or "").removeprefix("https://doi.org/")
        title = _text(item.get("title") or item.get("display_name"))
        year = item.get("publication_year")
        authors = [_text((authorship.get("author") or {}).get("display_name"))
                   for authorship in item.get("authorships") or []]
        authors = [author for author in authors if author]
        if not title or not authors or not isinstance(year, int):
            continue
        venue = _text((((item.get("primary_location") or {}).get("source") or {})
                       .get("display_name")))
        paper_id = ("openalex:" + openalex_id if openalex_id
                    else "doi:" + doi if doi else "local:" + title)
        records.append({
            "source_db": "openalex_zh" if language == "zh" else "openalex_intl",
            "paper_id": paper_id,
            "cite_key": "oa_" + re.sub(r"[^A-Za-z0-9_]", "_", openalex_id or doi or "work"),
            "title": title, "authors": authors, "year": year,
            "abstract": _reconstruct_abstract(item.get("abstract_inverted_index")),
            "doi": doi, "url": str(item.get("doi") or item.get("id") or ""),
            "venue": venue, "cited_by_count": item.get("cited_by_count") or 0,
            "language": "zh" if language == "zh" else _text(item.get("language") or "en"),
            "reading_scope": "abstract",
        })
    return records


def _openalex_query_sequence(groups):
    """Build a broad-to-narrow sequence: all concepts, then pairs, then core terms."""
    all_terms = [word for group in groups for word in group]
    sequence = [" ".join(dict.fromkeys(all_terms))]
    sequence.extend(" ".join(group) for group in groups)
    sequence.extend(group[0] for group in groups if group)
    return list(dict.fromkeys(query for query in sequence if query.strip()))


def search_openalex(queries, *, language=None, limit=12, timeout=20,
                    allow_empty=True, attempted_queries=None):
    """Search OpenAlex works; retry with narrower keyword groups on zero hits."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 25:
        raise ValueError("The OpenAlex result limit must be between 1 and 25")
    groups = _keyword_groups(queries)
    transport_errors = []
    for query in _openalex_query_sequence(groups):
        if attempted_queries is not None:
            attempted_queries.append(query)
        filters = ["language:zh", "has_abstract:true"] if language == "zh" else ["has_abstract:true"]
        url = OPENALEX_API + "?" + urlencode({
            "search": query, "per-page": str(max(2, limit * 2)),
            "sort": "relevance_score:desc", "filter": ",".join(filters),
        })
        request = Request(url, headers={"User-Agent": OPENALEX_UA,
                                        "Accept": "application/json"})
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.load(response)
        except Exception as exc:
            # Stop early on a transport error so a dead source cannot stall the run.
            transport_errors.append(f"{type(exc).__name__}: {exc}")
            break
        records = _openalex_records(payload, language)
        if records:
            return _unique(records)[:limit]
    if transport_errors:
        raise RuntimeError("OpenAlex request failed: " + transport_errors[-1])
    if allow_empty:
        return []
    raise ValueError("OpenAlex returned no usable papers")


def _english_queries(queries):
    return [query for query in (queries or []) if not _has_cjk(query)]


def _dedupe_multi_source(papers):
    """Deduplicate by normalized title and by DOI / arXiv / OpenAlex identifier."""
    unique, titles, identifiers = [], set(), set()
    for paper in papers:
        title_key = " ".join(TERM_PATTERN.findall(_text(paper.get("title")).casefold()))
        identifier = ((paper.get("doi") or "").strip().casefold()
                      or paper.get("paper_id") or paper.get("arxiv_id") or "")
        if (title_key and title_key in titles) or (identifier and identifier in identifiers):
            continue
        if title_key:
            titles.add(title_key)
        if identifier:
            identifiers.add(identifier)
        unique.append(paper)
    return unique


def search_multi_source(queries_en, queries_zh, *, sources=None, limit=12, timeout=20):
    """Search arXiv and OpenAlex with per-source fault tolerance and deduplication."""
    enabled = list(sources or ["arxiv", "openalex_intl", "openalex_zh"])
    unknown = [source for source in enabled
               if source not in {"arxiv", "openalex_intl", "openalex_zh"}]
    if unknown:
        raise ValueError("Unknown literature source: " + ", ".join(unknown))
    english = _english_queries(queries_en)
    chinese = [query for query in (queries_zh or []) if _has_cjk(query)] or list(queries_zh or [])
    papers, errors, attempted, counts = [], {}, [], {}
    if "arxiv" in enabled:
        if english:
            try:
                found = search_arxiv(english, limit=limit, timeout=timeout,
                                     allow_empty=True, attempted_queries=attempted)
                papers.extend(found)
                counts["arxiv"] = len(found)
            except Exception as exc:
                errors["arxiv"] = str(exc)
        else:
            errors["arxiv"] = "skipped: no English queries"
    for source, queries, language in (("openalex_intl", english, None),
                                      ("openalex_zh", chinese, "zh")):
        if source not in enabled:
            continue
        if not queries:
            if source == "openalex_zh" and any(_has_cjk(topic) for topic in queries_en or []):
                queries = list(queries_en)
            else:
                errors[source] = "skipped: no queries for this source"
                continue
        try:
            found = search_openalex(queries, language=language, limit=limit,
                                    timeout=timeout, allow_empty=True,
                                    attempted_queries=attempted)
            papers.extend(found)
            counts[source] = len(found)
        except Exception as exc:
            errors[source] = str(exc)
    unique = _dedupe_multi_source(papers)
    if not unique:
        raise ValueError("All enabled literature sources returned zero papers: "
                         + json.dumps(errors, ensure_ascii=False))
    return unique, {"errors": errors, "attempted_queries": attempted,
                    "sources": enabled, "counts": counts}


def _fetch_arxiv(expression, limit, timeout):
    params = urlencode({"search_query": expression, "start": 0,
                        "max_results": limit * 2, "sortBy": "relevance", "sortOrder": "descending"})
    request = Request(f"{ARXIV_API}?{params}", headers={
        "User-Agent": "JiuwenSwarmAgent/2.0 (research literature search)",
        "Accept": "application/atom+xml",
    })
    global _next_request
    try:
        # The arXiv legacy API permits one connection and one request every three seconds.
        with _request_lock:
            sleep(max(0, _next_request - monotonic()))
            _next_request = monotonic() + 3
            with urlopen(request, timeout=timeout) as response:
                xml = response.read(2_000_001)
        if len(xml) > 2_000_000:
            raise ValueError("arXiv Atom response exceeds 2 MB")
        papers = parse_atom(xml)
    except OSError as exc:
        raise RuntimeError(f"arXiv Atom request failed at {ARXIV_API}: {exc}") from exc
    return papers


def _take_excerpt(page_texts, limit=EXCERPT_LIMIT):
    chunks, length = [], 0
    for text in page_texts:
        if text := _text(text):
            chunks.append(text)
            length += len(text) + 1
            if length >= limit:
                break
    return " ".join(chunks)[:limit]


def _pdf_excerpt(path, limit=EXCERPT_LIMIT):
    import sys

    injected = sys.modules.get("fitz")
    has_mock_fitz = injected is not None and getattr(injected, "__file__", None) is None
    try:
        if has_mock_fitz:
            fitz = injected
        else:
            try:
                import pymupdf as fitz
            except ImportError:
                import fitz

        with fitz.open(path) as document:
            excerpt = _take_excerpt((page.get_text(sort=True) for page in document), limit=limit)
        if excerpt:
            return excerpt
    except Exception:
        # Optional PDF parsers can fail on imports or on individual documents.
        pass

    from pypdf import PdfReader

    with path.open("rb") as stream:
        return _take_excerpt((page.extract_text() for page in PdfReader(stream).pages), limit=limit)


def enrich_arxiv_papers(papers, pdf_dir, *, timeout=20, max_papers=3, excerpt_limit=EXCERPT_LIMIT):
    """Download top-ranked arXiv PDFs and attach extractable full-text excerpts."""
    for paper in papers:
        paper["reading_scope"] = "abstract"
    if max_papers <= 0:
        return
    for paper in papers[:max_papers]:
        identifier = _arxiv_id(paper["arxiv_id"])
        path = pdf_dir / f"{identifier.replace('/', '_')}.pdf"
        request = Request(f"https://arxiv.org/pdf/{identifier}.pdf", headers={
            "User-Agent": "JiuwenSwarmAgent/2.0 (research literature search)",
            "Accept": "application/pdf",
        })
        try:
            with urlopen(request, timeout=timeout) as response:
                data = response.read(PDF_MAX_BYTES + 1)
            if not data.startswith(b"%PDF-") or len(data) > PDF_MAX_BYTES:
                continue
            pdf_dir.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            excerpt = _pdf_excerpt(path, limit=excerpt_limit)
        except Exception:
            # A PDF is supplementary evidence. Keep the abstract on download or parser failure.
            continue
        if excerpt:
            paper.update(full_text_excerpt=excerpt, reading_scope="full_text_excerpt")


def _json_records(path):
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    records = payload.get("papers") if isinstance(payload, dict) else payload
    if not isinstance(records, list):
        raise ValueError("Expected a JSON array of literature records or an object with a papers array")
    return records


def _bib_entries(text):
    entries = []
    pattern = re.compile(r"@(?P<type>[A-Za-z]+)\s*\{\s*(?P<key>[^,\s]+)\s*,", re.S)
    for match in pattern.finditer(text):
        cursor, depth = match.end(), 1
        while cursor < len(text) and depth:
            if text[cursor] == "{":
                depth += 1
            elif text[cursor] == "}":
                depth -= 1
            cursor += 1
        fields = {}
        body = text[match.end():cursor - 1]
        field_pattern = re.compile(
            r"(?P<name>[A-Za-z_-]+)\s*=\s*(?P<value>\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|[A-Za-z0-9_]+)",
            re.S)
        for field in field_pattern.finditer(body):
            value = field.group("value").strip()
            if len(value) >= 2 and value[0] == "{" and value[-1] == "}":
                value = value[1:-1]
            elif len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                value = value[1:-1]
            fields[field.group("name").lower()] = value
        entries.append((match.group("key"), fields))
    return entries


def _bib_records(text):
    records = []
    for key, fields in _bib_entries(text):
        authors = [part.strip() for part in re.split(r"\s+and\s+",
                                                     fields.get("author", "")) if part.strip()]
        year = fields.get("year", "") or (fields.get("date", "") or "")[:4]
        venue = (fields.get("journal") or fields.get("booktitle")
                 or fields.get("venue") or fields.get("publisher") or "")
        title = fields.get("title", "")
        abstract = fields.get("abstract", "")
        if not abstract and title:
            # CNKI/Zotero exports often omit abstracts; keep a provenance-marked
            # placeholder so the record remains usable instead of failing the run.
            abstract = (f"{title}. {venue + '，' if venue else ''}"
                        "本地 BibTeX 导入（原文未提供摘要）。")
        records.append({
            "source_db": "file", "cite_key": key, "title": title,
            "authors": authors, "year": year,
            "abstract": abstract, "doi": fields.get("doi", ""),
            "url": fields.get("url", ""), "venue": venue,
            "language": fields.get("language", "") or ("zh" if _has_cjk(title) else "en"),
        })
    return records


def load_literature(path):
    """Load caller-provided Atom XML, JSON or BibTeX metadata without any HTTP request."""
    path = Path(path)
    if path.suffix.lower() == ".bib":
        papers = _unique(_bib_records(path.read_text(encoding="utf-8-sig")))
    elif path.suffix.lower() in {".xml", ".atom"}:
        papers = parse_atom(path.read_bytes())
    else:
        papers = _unique(_json_records(path))
    if not papers:
        raise ValueError("The injected literature file contains no papers")
    return papers[:12]


def offline_literature(topic):
    """Use provenance-marked metadata for testing the pipeline without a literature search."""
    normalized_topic = " ".join(TERM_PATTERN.findall(topic.casefold()))
    records = _json_records(FIXTURE)
    return _unique(record for record in records
                   if not record.get("topics") or any(term in normalized_topic for term in record["topics"]))


RELEVANCE_MIN = 2
REVIEW_USES = ("claim", "compare", "baseline", "context")


def _parse_reviews(answer, records, source):
    judged = answer.get("reviews") if isinstance(answer, dict) else None
    if not isinstance(judged, list) or len(judged) != len(records):
        raise ValueError("Literature review must cover every retrieved paper")
    by_key = {paper["cite_key"]: paper for paper in records}
    entries = []
    for item in judged:
        if not isinstance(item, dict) or item.get("cite_key") not in by_key:
            raise ValueError("Literature review cites an unknown key")
        relevance = item.get("relevance")
        if isinstance(relevance, bool) or not isinstance(relevance, int) or not 1 <= relevance <= 5:
            raise ValueError("Literature relevance must be an integer from 1 to 5")
        use = item.get("use")
        if use not in REVIEW_USES:
            raise ValueError("Literature use must be claim/compare/baseline/context")
        limitation = item.get("limitation")
        if not isinstance(limitation, str) or not limitation.strip():
            raise ValueError("Literature limitation must be nonempty text")
        paper = by_key[item["cite_key"]]
        entries.append({
            "cite_key": paper["cite_key"], "title": paper["title"],
            "arxiv_id": paper.get("arxiv_id", ""), "authors": paper.get("authors", []),
            "year": paper.get("year"), "source": paper.get("source_db") or source,
            "source_db": paper.get("source_db") or source,
            "paper_id": paper.get("paper_id", ""), "doi": paper.get("doi", ""),
            "venue": paper.get("venue", ""), "cited_by_count": paper.get("cited_by_count", 0),
            "language": paper.get("language", ""),
            "reading_scope": paper.get("reading_scope", "abstract"),
            "relevance": relevance, "use": use, "limitation": limitation.strip(),
            "verified": bool(paper.get("title") and (
                paper.get("arxiv_id") or paper.get("doi") or paper.get("paper_id"))),
        })
    return entries


def review_literature(llm, skills, root, topic, papers, *, source="unknown", max_papers=8,
                      language=None):
    """Audit retrieved papers and ask the model to judge relevance and intended use."""
    records = list(papers)[:max_papers]
    if not records:
        raise ValueError("Literature review requires at least one paper")
    skill = skills.load("literature_review", "literature_review")
    payload_papers = []
    for paper in records:
        item = {
            "cite_key": paper["cite_key"], "title": paper["title"],
            "abstract": paper.get("abstract", ""), "arxiv_id": paper.get("arxiv_id", ""),
            "source_db": paper.get("source_db", "arxiv"), "venue": paper.get("venue", ""),
            "cited_by_count": paper.get("cited_by_count", 0),
            "language": paper.get("language", ""),
            "reading_scope": paper.get("reading_scope", "abstract"),
        }
        if paper.get("full_text_excerpt"):
            item["full_text_excerpt"] = paper["full_text_excerpt"]
        payload_papers.append(item)
    entries = call_with_schema_retry(
        llm, "literature_review", skill,
        {"topic": topic, "language": language or "en", "papers": payload_papers},
        lambda answer: _parse_reviews(answer, records, source))
    by_source = {}
    for entry in entries:
        bucket = by_source.setdefault(entry["source_db"], {"hits": 0, "accepted": 0})
        bucket["hits"] += 1
        if entry["relevance"] >= RELEVANCE_MIN:
            bucket["accepted"] += 1
    report = {
        "topic": topic, "source": source, "language": language or "en",
        "paper_count": len(entries),
        "accepted": sum(1 for entry in entries if entry["relevance"] >= RELEVANCE_MIN),
        "rejected": [entry["cite_key"] for entry in entries
                     if entry["relevance"] < RELEVANCE_MIN],
        "verified": sum(1 for entry in entries if entry["verified"]),
        "by_source": by_source,
        "by_source_hits": {name: bucket["hits"] for name, bucket in by_source.items()},
        "by_source_accepted": {name: bucket["accepted"] for name, bucket in by_source.items()},
        "papers": entries,
    }
    dump(Path(root) / "literature/review.json", report)
    return report


def filter_literature(review, papers, *, protected_keys=(), min_relevance=RELEVANCE_MIN,
                      fallback=3, root=None):
    """Keep useful papers, always keep cited keys, and never return an empty set."""
    entries = review.get("papers") if isinstance(review, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError("Literature filter requires review entries")
    by_key = {paper["cite_key"]: paper for paper in papers}
    protected = set(protected_keys)
    qualified = [entry for entry in entries
                 if entry["relevance"] >= min_relevance or entry["cite_key"] in protected]
    fallback_applied = not qualified
    kept = (qualified if qualified
            else sorted(entries, key=lambda entry: entry["relevance"], reverse=True)[:fallback])
    kept_keys = [entry["cite_key"] for entry in kept]
    report = {
        "min_relevance": min_relevance, "kept": kept_keys,
        "dropped": [entry["cite_key"] for entry in entries if entry["cite_key"] not in kept_keys],
        "protected": sorted(protected), "fallback_applied": fallback_applied,
    }
    if root is not None:
        dump(Path(root) / "literature/filtered.json", report)
    return [by_key[key] for key in kept_keys if key in by_key], report


def to_bibtex(papers):
    escapes = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "&": r"\&", "%": r"\%",
               "_": r"\_", "#": r"\#", "$": r"\$", "^": r"\textasciicircum{}",
               "~": r"\textasciitilde{}"}

    def tex(text):
        return "".join(escapes.get(character, character) for character in text)

    entries = []
    for paper in papers:
        if paper.get("source_db", "arxiv") != "arxiv":
            venue = paper.get("venue", "")
            lowered = venue.casefold()
            entry_type = ("@inproceedings" if any(word in lowered for word in (
                "conference", "proceedings", "iclr", "neurips", "acl", "cvpr", "icml"))
                else "@article" if venue else "@misc")
            fields = [f"  title = {{{{{tex(paper['title'])}}}}},",
                      f"  author = {{{' and '.join(tex(author) for author in paper['authors'])}}},",
                      f"  year = {{{paper['year']}}},"]
            if entry_type == "@inproceedings":
                fields.append(f"  booktitle = {{{tex(venue)}}},")
            elif entry_type == "@article":
                fields.append(f"  journal = {{{tex(venue)}}},")
            if paper.get("doi"):
                fields.append(f"  doi = {{{paper['doi']}}},")
            if paper.get("url"):
                fields.append(f"  url = {{{paper['url']}}},")
            fields.append("}")
            entries.append("\n".join([f"{entry_type}{{{paper['cite_key']},"] + fields))
            continue
        entries.append("\n".join([
            f"@misc{{{paper['cite_key']},",
            f"  title = {{{{{tex(paper['title'])}}}}},",
            f"  author = {{{' and '.join(tex(author) for author in paper['authors'])}}},",
            f"  year = {{{paper['year']}}},",
            "  archivePrefix = {arXiv},",
            f"  eprint = {{{paper['arxiv_id']}}},",
            f"  howpublished = {{arXiv:{paper['arxiv_id']}}},",
            f"  url = {{{paper['url']}}},",
            "}",
        ]))
    return "\n\n".join(entries) + "\n"
