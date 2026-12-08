"""Retrieve arXiv metadata and preserve the evidence used in a run."""

import json
import re
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree


ARXIV_API = "https://export.arxiv.org/api/query"
ATOM = {"a": "http://www.w3.org/2005/Atom"}
ID_PATTERN = re.compile(r"(?P<base>\d{4}\.\d{4,5}|[a-z][a-z\d.-]*/\d{7})(?:v[1-9]\d*)?")
KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
TERM_PATTERN = re.compile(r"[^\W_]+(?:[-'’][^\W_]+)*")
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


def arxiv_query(queries):
    """Compile concept groups to conjunctive clauses in one ranked search."""
    if not isinstance(queries, list) or not 2 <= len(queries) <= 3:
        raise ValueError("Expected two or three literature search queries")
    clauses = []
    for query in queries:
        if not isinstance(query, str) or not 1 <= len(query) <= 240:
            raise ValueError("Each literature query must be a short concept group")
        concepts = [" ".join(TERM_PATTERN.findall(term)) for term in re.split(r"[,，]", query)]
        concepts = list(dict.fromkeys(term.casefold() for term in concepts if term))
        if not concepts:
            raise ValueError("A literature query contains no search terms")
        clause = " AND ".join(f'all:"{concept}"' for concept in concepts)
        clauses.append(f"({clause})" if len(concepts) > 1 else clause)
    if len(set(clauses)) != len(clauses):
        raise ValueError("Literature search queries must be distinct")
    return " OR ".join(clauses)


def search_arxiv(queries, *, limit=10, timeout=20, allow_empty=False):
    """Fetch a ranked batch from the legacy arXiv API, with no synthetic fallback."""
    if not 8 <= limit <= 12:
        raise ValueError("The literature result limit must be between 8 and 12")
    params = urlencode({"search_query": arxiv_query(queries), "start": 0,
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
    if not papers and not allow_empty:
        raise RuntimeError("arXiv returned no papers for the search queries")
    return papers[:limit]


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
