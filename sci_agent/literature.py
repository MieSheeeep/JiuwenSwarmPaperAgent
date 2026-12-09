"""Retrieve arXiv metadata and preserve the evidence used in a run."""

import json
import re
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from .tree import dump


ARXIV_API = "https://export.arxiv.org/api/query"
ATOM = {"a": "http://www.w3.org/2005/Atom"}
ID_PATTERN = re.compile(r"(?P<base>\d{4}\.\d{4,5}|[a-z][a-z\d.-]*/\d{7})(?:v[1-9]\d*)?")
KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
TERM_PATTERN = re.compile(r"[^\W_]+(?:[-'’][^\W_]+)*")
SEARCH_STOPWORDS = set(
    "a about all an and are as at by for from how in is not of on or the this to using with".split()
)
PDF_MAX_BYTES = 25 * 1024 * 1024
EXCERPT_LIMIT = 3500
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
    """Validate records from both Atom and locally provided metadata."""
    if not isinstance(record, dict):
        raise ValueError("Each literature record must be an object")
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


def _unique(records):
    papers, identifiers, keys = [], set(), set()
    for record in records:
        paper = _paper(record)
        if paper["arxiv_id"] in identifiers:
            continue
        if paper["cite_key"].casefold() in keys:
            raise ValueError(f"Duplicate citation key: {paper['cite_key']}")
        papers.append(paper)
        identifiers.add(paper["arxiv_id"])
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
    if not 8 <= limit <= 12:
        raise ValueError("The literature result limit must be between 8 and 12")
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


def _take_excerpt(page_texts):
    chunks, length = [], 0
    for text in page_texts:
        if text := _text(text):
            chunks.append(text)
            length += len(text) + 1
            if length >= EXCERPT_LIMIT:
                break
    return " ".join(chunks)[:EXCERPT_LIMIT]


def _pdf_excerpt(path):
    try:
        import fitz

        with fitz.open(path) as document:
            excerpt = _take_excerpt(page.get_text(sort=True) for page in document)
        if excerpt:
            return excerpt
    except Exception:
        # Optional PDF parsers can fail on imports or on individual documents.
        pass

    from pypdf import PdfReader

    with path.open("rb") as stream:
        return _take_excerpt(page.extract_text() for page in PdfReader(stream).pages)


def enrich_arxiv_papers(papers, pdf_dir, *, timeout=20):
    """Download the three highest-ranked PDFs and attach any extractable text."""
    for paper in papers:
        paper["reading_scope"] = "abstract"
    for paper in papers[:3]:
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
            excerpt = _pdf_excerpt(path)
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


def load_literature(path):
    """Load caller-provided Atom XML or JSON metadata without any HTTP request."""
    path = Path(path)
    if path.suffix.lower() in {".xml", ".atom"}:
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


def review_literature(llm, skills, root, topic, papers, *, source="unknown", max_papers=8):
    """Audit retrieved papers and ask the model to judge relevance and intended use."""
    records = list(papers)[:max_papers]
    if not records:
        raise ValueError("Literature review requires at least one paper")
    skill = skills.load("literature_review", "iclr_peer_review")
    answer = llm.complete("literature_review", skill, {
        "topic": topic,
        "papers": [{"cite_key": p["cite_key"], "title": p["title"],
                    "abstract": p.get("abstract", ""), "arxiv_id": p.get("arxiv_id", "")}
                   for p in records],
    })
    judged = answer.get("reviews") if isinstance(answer, dict) else None
    if not isinstance(judged, list) or len(judged) != len(records):
        raise ValueError("Literature review must cover every retrieved paper")
    by_key = {p["cite_key"]: p for p in records}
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
        paper = by_key[item["cite_key"]]
        entries.append({
            "cite_key": paper["cite_key"], "title": paper["title"],
            "arxiv_id": paper.get("arxiv_id", ""), "authors": paper.get("authors", []),
            "year": paper.get("year"), "source": source,
            "relevance": relevance, "use": use,
            "limitation": str(item.get("limitation", "")).strip(),
            "verified": bool(paper.get("arxiv_id") and paper.get("title")),
        })
    report = {
        "topic": topic, "source": source, "paper_count": len(entries),
        "accepted": sum(1 for entry in entries if entry["relevance"] >= RELEVANCE_MIN),
        "rejected": [entry["cite_key"] for entry in entries
                     if entry["relevance"] < RELEVANCE_MIN],
        "verified": sum(1 for entry in entries if entry["verified"]),
        "papers": entries,
    }
    dump(Path(root) / "literature/review.json", report)
    return report


def to_bibtex(papers):
    escapes = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "&": r"\&", "%": r"\%",
               "_": r"\_", "#": r"\#", "$": r"\$", "^": r"\textasciicircum{}",
               "~": r"\textasciitilde{}"}

    def tex(text):
        return "".join(escapes.get(character, character) for character in text)

    entries = []
    for paper in papers:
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
