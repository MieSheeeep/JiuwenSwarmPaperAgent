import json
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest

from sci_agent import literature
from sci_agent.researcher import Researcher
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
        '(all:"model selection" AND all:"variance") OR all:"benchmark variance"']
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

    class Model:
        def complete(self, stage, skill, payload):
            assert stage == "research" and payload["source"] == "file"
            assert payload["papers"][0]["cite_key"] == "fixture_estimation"
            return {
                "review_matrix": [{"cite_key": "fixture_estimation", "method": "Estimation", "limitation": "Scope"}],
                "research_gaps": ["Uncertain effect under correlated noise."],
                "candidate_ideas": [
                    {"title": "A", "method": "Weight samples", "tradeoff": "Tuning"},
                    {"title": "B", "method": "Use block samples", "tradeoff": "Variance"},
                ],
                "proposal": {"title": "Estimation under correlated noise", "research_question": "Does A help?",
                             "hypothesis": "A lowers error", "proposed_method": "Weight samples",
                             "baselines": ["Uniform weights"], "ablation_plan": ["Omit adaptation"],
                             "metrics": ["Mean squared error, lower is better"]},
            }

    papers, proposal = Researcher(Model(), Skills(tmp_path), tmp_path).run(
        "Numerical estimation under correlated noise", literature_file=fixture,
    )
    assert papers[0]["url"] == "https://arxiv.org/abs/2401.00001"
    assert proposal["topic"] == "Numerical estimation under correlated noise"
    search = json.loads((tmp_path / "literature/search.json").read_text(encoding="utf-8"))
    assert search["source"] == "file" and search["paper_count"] == 1
    assert "@misc{fixture_estimation," in (tmp_path / "references.bib").read_text(encoding="utf-8")
