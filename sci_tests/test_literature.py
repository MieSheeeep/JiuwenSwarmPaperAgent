import json
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest

from sci_agent import literature
from sci_agent.ideation import IdeationAgent
from sci_agent.llm import OfflineMockLLM
from sci_agent.skills import Skills


def entry(arxiv_id, title, authors=("Jane Doe", "John Smith"), year=2024):
    author_tags = "".join(f"<author><name>{author}</name></author>" for author in authors)
    return f"""<entry>
      <id>http://arxiv.org/abs/{arxiv_id}</id>
      <title>{title}</title>
      <published>{year}-02-12T00:00:00Z</published>
      <summary>  An abstract
        with wrapped lines. </summary>
      {author_tags}
    </entry>"""


def feed(*entries):
    return ('<feed xmlns="http://www.w3.org/2005/Atom">' + "".join(entries) + "</feed>").encode()


def test_atom_parsing_deduplicates_versions_and_exports_bibtex():
    papers = literature.parse_atom(feed(
        entry("2402.01234v2", "Sampling\n &amp; Measurement"),
        entry("2402.01234v1", "Earlier title"),
        entry("cond-mat/9912345v3", "A legacy identifier", year=1999),
    ))

    assert papers == [
        {"arxiv_id": "2402.01234", "title": "Sampling & Measurement",
         "authors": ["Jane Doe", "John Smith"], "year": 2024,
         "abstract": "An abstract with wrapped lines.",
         "url": "https://arxiv.org/abs/2402.01234v2", "cite_key": "arxiv2402_01234"},
        {"arxiv_id": "cond-mat/9912345", "title": "A legacy identifier",
         "authors": ["Jane Doe", "John Smith"], "year": 1999,
         "abstract": "An abstract with wrapped lines.",
         "url": "https://arxiv.org/abs/cond-mat/9912345v3", "cite_key": "arxivcond_mat_9912345"},
    ]
    bibtex = literature.to_bibtex(papers)
    assert bibtex.count("@misc{") == 2
    assert "@misc{arxiv2402_01234," in bibtex
    assert r"title = {{Sampling \& Measurement}}" in bibtex
    assert "author = {Jane Doe and John Smith}" in bibtex
    assert "year = {2024}" in bibtex
    assert "eprint = {2402.01234}" in bibtex


def test_arxiv_search_requests_ranked_atom_and_limits_unique_results(monkeypatch):
    calls = []

    def opener(request, *, timeout):
        calls.append((request.full_url, timeout))
        articles = [entry(f"2402.{index:05d}", f"Article {index}") for index in range(15)]
        return BytesIO(feed(*articles))

    monkeypatch.setattr(literature, "urlopen", opener)
    papers = literature.search_arxiv(["model selection, variance", "benchmark variance"], timeout=7)

    assert len(calls) == 1
    url, timeout = calls[0]
    parts = urlsplit(url)
    assert (parts.scheme, parts.netloc, parts.path, timeout) == (
        "https", "export.arxiv.org", "/api/query", 7)
    parameters = parse_qs(parts.query)
    assert parameters["search_query"] == [
        '(all:model AND all:selection AND all:variance) OR (all:benchmark AND all:variance)']
    assert parameters["sortBy"] == ["relevance"]
    assert len(papers) == 10 and papers[-1]["title"] == "Article 9"


def test_atom_api_error_is_never_turned_into_a_citation():
    response = b'<entry><id>https://arxiv.org/api/errors#incorrect_id_format</id></entry>'
    with pytest.raises(ValueError, match="arXiv API error"):
        literature.parse_atom(feed(response.decode()))


def test_injected_metadata_preserves_citation_keys_and_records_provenance(tmp_path, monkeypatch):
    fixture = tmp_path / "papers.json"
    fixture.write_text(json.dumps([{
        "arxiv_id": "2401.00001", "title": "Fixture for numerical estimation", "authors": ["Example Author"],
        "year": 2024, "abstract": "An injected test abstract.", "cite_key": "fixture_estimation",
    }]), encoding="utf-8")

    def unexpected_http(*args, **kwargs):
        pytest.fail("Injected literature must bypass arXiv")

    monkeypatch.setattr(literature, "urlopen", unexpected_http)

    papers, proposal = IdeationAgent(OfflineMockLLM(), Skills(tmp_path), tmp_path).run(
        "Numerical estimation under correlated noise", literature_file=fixture,
    )
    assert papers[0]["url"] == "https://arxiv.org/abs/2401.00001"
    assert proposal["topic"] == "Numerical estimation under correlated noise"
    search = json.loads((tmp_path / "literature/search.json").read_text(encoding="utf-8"))
    assert search["source"] == "file" and search["paper_count"] == 1
    assert "@misc{fixture_estimation," in (tmp_path / "references.bib").read_text(encoding="utf-8")


def test_multiword_search_broadens_after_zero_results(monkeypatch):
    expressions = []

    def opener(request, *, timeout):
        expression = parse_qs(urlsplit(request.full_url).query)["search_query"][0]
        expressions.append(expression)
        if len(expressions) == 1 or '"' in expression:
            return BytesIO(feed())
        return BytesIO(feed(entry("2401.00001", "Context compression")))

    monkeypatch.setattr(literature, "urlopen", opener)
    monkeypatch.setattr(literature, "sleep", lambda delay: None)
    papers = literature.search_arxiv([
        "adaptive context compression long-horizon llm agents",
        "the benchmarks for language agents",
    ])

    assert papers[0]["title"] == "Context compression"
    assert expressions[0] == (
        "(all:adaptive AND all:context AND all:compression AND all:long) OR "
        "(all:benchmarks AND all:language AND all:agents)"
    )
    assert expressions[1].count(" AND ") < expressions[0].count(" AND ")


def test_live_ideation_exports_pdf_excerpt_and_reflects_on_it(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    pdf_urls = []
    excerpt = "Methods: paired comparisons under controlled context budgets."

    def opener(request, *, timeout):
        if urlsplit(request.full_url).path.startswith("/pdf/"):
            pdf_urls.append(request.full_url)
            return BytesIO(b"%PDF-test" if len(pdf_urls) == 1 else b"unavailable")
        return BytesIO(feed(*(entry(f"2401.{i:05d}", f"Evidence {i}") for i in range(4))))

    class Document:
        def __enter__(self):
            return [SimpleNamespace(get_text=lambda **kwargs: excerpt)]

        def __exit__(self, *args):
            pass

    class InspectingLLM(OfflineMockLLM):
        def complete(self, stage, skill, payload):
            if stage == "novelty_reflection":
                assert payload["papers"][0]["full_text_excerpt"] == excerpt
            return super().complete(stage, skill, payload)

    monkeypatch.setitem(sys.modules, "fitz", SimpleNamespace(open=lambda path: Document()))
    monkeypatch.setattr(literature, "urlopen", opener)
    monkeypatch.setattr(literature, "sleep", lambda delay: None)

    IdeationAgent(InspectingLLM(), Skills(tmp_path), tmp_path).run(
        "Adaptive Context Compression for Long-Horizon LLM Agents", live=True,
    )
    papers = json.loads((tmp_path / "literature/papers.json").read_text(encoding="utf-8"))
    assert len(pdf_urls) == 3 and pdf_urls[0] == "https://arxiv.org/pdf/2401.00000.pdf"
    assert (tmp_path / "literature/pdfs/2401.00000.pdf").read_bytes() == b"%PDF-test"
    assert papers[0]["reading_scope"] == "full_text_excerpt"
    assert papers[0]["full_text_excerpt"] == excerpt
    assert all(paper["reading_scope"] == "abstract" and "full_text_excerpt" not in paper
               for paper in papers[1:])
