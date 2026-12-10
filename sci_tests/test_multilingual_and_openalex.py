"""Multi-source literature, Chinese compatibility, context trimming and resume."""

import io
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from sci_agent import literature, web
from sci_agent.analysis import summarize, validate_analysis
from sci_agent.config import Config
from sci_agent.llm import OfflineMockLLM
from sci_agent.method import design_method
from sci_agent.orchestrator import ResearchOrchestrator
from sci_agent.reviewer import ReviewerAgent, enforce_decision_gate, is_hard_reject
from sci_agent.reviewer import validate as validate_review
from sci_agent.sandbox import execute
from sci_agent.skills import Skills
from sci_agent.writeup import SECTION_TITLES_ZH

from sci_tests.test_literature import entry, feed

TOPIC_ZH = "面向大模型智能体的自适应上下文压缩"


def openalex_payload(title="大语言模型智能体的上下文记忆机制", doi="10.1234/test",
                     language="zh", cited_by_count=12):
    return {"results": [{
        "id": "https://openalex.org/W43912345",
        "doi": "https://doi.org/" + doi,
        "title": title,
        "publication_year": 2024,
        "authorships": [{"author": {"display_name": "张三"}},
                        {"author": {"display_name": "李四"}}],
        "primary_location": {"source": {"display_name": "软件学报"}},
        "cited_by_count": cited_by_count,
        "language": language,
        "abstract_inverted_index": {"大语言": [0], "模型": [1], "智能体": [2], "的": [3],
                                    "上下文": [4], "记忆": [5], "机制": [6], "。": [7]},
    }]}


def test_search_openalex_restores_chinese_abstract_and_metadata(monkeypatch):
    calls = []

    def opener(request, *, timeout):
        calls.append(request.full_url)
        return io.BytesIO(json.dumps(openalex_payload(), ensure_ascii=False).encode("utf-8"))

    monkeypatch.setattr(literature, "urlopen", opener)
    papers = literature.search_openalex(["大语言模型 智能体 上下文"], language="zh")

    assert len(calls) == 1
    assert papers[0]["abstract"] == "大语言模型智能体的上下文记忆机制。"
    assert papers[0]["venue"] == "软件学报"
    assert papers[0]["cited_by_count"] == 12
    assert papers[0]["source_db"] == "openalex_zh" and papers[0]["language"] == "zh"
    assert papers[0]["cite_key"] == "oa_W43912345"
    query = parse_qs(urlsplit(calls[0]).query)
    assert query["filter"] == ["language:zh,has_abstract:true"]
    assert query["search"] == ["大语言模型 智能体 上下文"]


def test_search_multi_source_deduplicates_and_records_source_failure(monkeypatch):
    def opener(request, *, timeout):
        if "api.openalex.org" in request.full_url:
            return io.BytesIO(json.dumps(openalex_payload(
                title="Same Paper", doi="10.5555/same", language="en",
                cited_by_count=9), ensure_ascii=False).encode("utf-8"))
        return io.BytesIO(feed(entry("2401.00001", "Same Paper")))

    monkeypatch.setattr(literature, "urlopen", opener)
    monkeypatch.setattr(literature, "sleep", lambda delay: None)
    monkeypatch.setattr(literature, "_next_request", 0.0)
    papers, meta = literature.search_multi_source(
        ["Same Paper"], ["同一篇论文"], sources=["arxiv", "openalex_intl", "openalex_zh"])
    assert len(papers) == 1
    assert meta["counts"]["arxiv"] == 1 and meta["counts"]["openalex_intl"] == 1

    def failing_opener(request, *, timeout):
        if "api.openalex.org" in request.full_url:
            raise OSError("openalex down")
        return io.BytesIO(feed(entry("2401.00002", "Healthy arXiv Paper")))

    monkeypatch.setattr(literature, "urlopen", failing_opener)
    papers, meta = literature.search_multi_source(
        ["healthy arxiv"], ["健康文献"], sources=["arxiv", "openalex_intl", "openalex_zh"])
    assert [paper["title"] for paper in papers] == ["Healthy arXiv Paper"]
    assert "openalex_intl" in meta["errors"] and "openalex_zh" in meta["errors"]


def test_cnki_style_bibtex_imports_chinese_fields(tmp_path):
    path = tmp_path / "cnki.bib"
    path.write_text(
        "@article{zh2024_001,\n"
        "  title = {大语言模型智能体的上下文压缩方法},\n"
        "  author = {张三 and 李四},\n"
        "  journal = {软件学报},\n"
        "  year = {2024},\n"
        "  language = {zh}\n"
        "}\n", encoding="utf-8")
    papers = literature.load_literature(path)
    assert papers[0]["title"] == "大语言模型智能体的上下文压缩方法"
    assert papers[0]["authors"] == ["张三", "李四"]
    assert papers[0]["venue"] == "软件学报"
    assert papers[0]["language"] == "zh" and papers[0]["source_db"] == "file"
    assert "未提供摘要" in papers[0]["abstract"]
    bibtex = literature.to_bibtex(papers)
    for line in bibtex.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith(("@", "}")):
            assert stripped.endswith(","), bibtex


def test_chinese_offline_pipeline_end_to_end(tmp_path):
    root = tmp_path / "zh-run"
    root.mkdir()
    (root / "brief.json").write_text(json.dumps({
        "topic": TOPIC_ZH, "agent_axis": "context_engineering",
        "extra_requirements": "", "budget_preset": "quick", "supplements": [],
    }, ensure_ascii=False), encoding="utf-8")
    summary = ResearchOrchestrator(
        Config(topic=TOPIC_ZH, mode="offline", timeout=30), root).run()
    assert summary["status"] == "complete"
    assert summary["language"] == "zh"
    paper = (root / "paper.md").read_text(encoding="utf-8")
    for title in SECTION_TITLES_ZH.values():
        assert f"## {title}" in paper
    assert "## Abstract" not in paper
    tex = (root / "paper.tex").read_text(encoding="utf-8")
    assert "ctex" in tex and "匿名作者" in tex and r"\section{引言}" in tex
    review = json.loads((root / "literature/review.json").read_text(encoding="utf-8"))
    assert review["language"] == "zh"
    assert "offline_zh" in review["by_source"]
    assert review["by_source"]["offline_zh"]["hits"] >= 1
    assert (root / "figures/search_tree.png").is_file()


def test_sandbox_sets_utf8_and_chinese_matplotlib(tmp_path):
    pytest.importorskip("matplotlib")
    script = tmp_path / "chinese_plot.py"
    script.write_text(
        "import os, json\n"
        "print('中文输出正常')\n"
        "assert os.environ.get('PYTHONUTF8') == '1'\n"
        "import matplotlib\n"
        "matplotlib.use('Agg')\n"
        "import matplotlib.pyplot as plt\n"
        "fig, ax = plt.subplots(figsize=(8, 4))\n"
        "ax.plot([1, 2], [1, 2])\n"
        "ax.set_title('中文标题')\n"
        "ax.set_xlabel('轮次')\n"
        "ax.set_ylabel('召回率')\n"
        "fig.savefig('figures/comparison.png')\n"
        "plt.close(fig)\n"
        "json.dump({'main_table': [{'Method': '所提方法', 'Recall': 0.8}],"
        " 'ablation_table': [],"
        " 'primary_metric': {'name': '平均 top-k 召回率', 'direction': 'max', 'value': 0.8},"
        " 'failure_analysis': '无'}, open('results.json', 'w', encoding='utf-8'), ensure_ascii=False)\n",
        encoding="utf-8")
    output = tmp_path / "attempt"
    result = execute(script, output, timeout=60, final_stage=False)
    assert result.returncode == 0, result.stderr
    assert "中文输出正常" in result.stdout
    rc = (output / "mpl" / "matplotlibrc").read_text(encoding="utf-8")
    assert "Microsoft YaHei" in rc and "axes.unicode_minus : False" in rc


def test_reviewer_chinese_section_aliases_and_gate():
    review = {
        "scores": {"Originality": 3, "Quality": 3, "Clarity": 3, "Significance": 3,
                   "Overall": 4, "Confidence": 3},
        "Strengths": ["贡献清晰。"],
        "Weaknesses": [{"section": "方法", "issue": "缺少解释。", "recommendation": "补充说明。"},
                       {"section": "实验与结果", "issue": "缺少方差。", "recommendation": "报告标准误。"},
                       {"section": "讨论与局限性", "issue": "范围不清。", "recommendation": "补充局限性。"}],
        "Questions": ["能否在真实数据上验证？"],
        "Decision": "弱接收",
    }
    validate_review(review)
    assert [item["section"] for item in review["Weaknesses"]] == [
        "Method", "Experiments & Results", "Discussion & Limitations"]
    scores = {"Originality": 2, "Quality": 2, "Clarity": 2, "Significance": 2,
              "Overall": 4, "Confidence": 3}
    assert enforce_decision_gate(scores, "弱接收") == ("Reject", "弱接收", True)
    assert enforce_decision_gate(scores, "接收")[2] is True
    assert is_hard_reject("拒稿") is True
    assert is_hard_reject("边界拒稿") is False


def test_analysis_accepts_chinese_columns_and_percentage_evidence():
    results = {
        "primary_metric": {"name": "平均准确率", "direction": "max"},
        "main_table": [{"方法": "所提方法", "准确率": 0.842, "标准误": 0.01},
                       {"方法": "基线", "准确率": 0.75, "标准误": 0.01}],
        "ablation_table": [{"方案": "无辅助", "准确率": 0.78}],
        "protocol": {},
    }
    stats = summarize(results)
    assert stats["metric_column"] == "准确率"
    evidence = (f"准确率达到 {stats['proposed']['value']:.3f}，"
                f"提升 {stats['relative_gain'] * 100:.2f}%")
    validate_analysis({"findings": [{"claim": "准确率有所提升。", "evidence": evidence,
                                    "implication": "质量感知选择有效。"}],
                       "caveats": ["合成代理数据"]}, stats)
    with pytest.raises(ValueError, match="unrecorded number"):
        validate_analysis({"findings": [{"claim": "准确率提升 99.99%。", "evidence": "0.842",
                                        "implication": "有效。"}],
                           "caveats": ["合成代理数据"]}, stats)


def test_context_trimming_removes_candidates_and_full_text_excerpts(tmp_path):
    idea = {
        "title": "A Candidate", "problem": "p", "hypothesis": "h", "method_design": "m",
        "baselines": ["Uniform"], "ablation_plan": ["No aux"],
        "evaluation_metric": {"name": "mean recall", "direction": "max", "benchmark": "b"},
        "candidates": [{"title": "Loser 1"}, {"title": "Loser 2"}],
    }
    papers = [{"cite_key": "k1", "title": "Paper", "abstract": "a",
               "full_text_excerpt": "x" * 3500}]

    class Capture:
        def __init__(self):
            self.payloads = []

        def complete(self, stage, skill, payload):
            self.payloads.append((stage, payload))
            return {"steps": [{"name": "read", "operation": "read", "description": "d",
                               "inputs": ["i"], "outputs": ["o"]}] * 3,
                    "hyperparameters": {"budget": 8}, "complexity": "O(n)",
                    "baseline_map": {"Uniform": "u"}, "ablation_map": {"No aux": "n"},
                    "predictions": ["p"]}

    model = Capture()
    design_method(model, Skills(tmp_path), tmp_path, idea, papers)
    _, payload = model.payloads[0]
    assert "candidates" not in payload["idea"]
    assert "full_text_excerpt" not in payload["papers"][0]

    class ReviewCapture(Capture):
        def complete(self, stage, skill, payload):
            self.payloads.append((stage, payload))
            return {"scores": {"Originality": 3, "Quality": 3, "Clarity": 3,
                               "Significance": 3, "Overall": 5, "Confidence": 3},
                    "Strengths": ["s"], "Weaknesses": [{"section": "Method", "issue": "i",
                                                          "recommendation": "r"}],
                    "Questions": ["q"], "Decision": "接收"}

    reviewer_model = ReviewCapture()
    ReviewerAgent(reviewer_model, Skills(tmp_path), tmp_path).review(
        "paper", papers, {"main_table": [], "ablation_table": []}, [], round_number=2,
        language="zh")
    _, review_payload = reviewer_model.payloads[0]
    assert "full_text_excerpt" not in review_payload["papers"][0]
    assert review_payload["language"] == "zh"


def test_revise_failed_run_preserves_completed_stages_and_finishes(tmp_path, monkeypatch):
    root = tmp_path / "resume-run"
    topic = "Budget-aware evidence selection for retrieval agents"

    class FailingLLM(OfflineMockLLM):
        def complete(self, stage, skill, payload):
            if stage == "method_design":
                raise RuntimeError("synthetic method failure")
            return super().complete(stage, skill, payload)

    with pytest.raises(RuntimeError, match="synthetic method failure"):
        ResearchOrchestrator(Config(topic=topic, mode="offline", timeout=30),
                             root, FailingLLM()).run()
    failed = json.loads((root / "run_summary.json").read_text(encoding="utf-8"))
    assert failed["status"] == "failed" and failed["failed_stage"] == "method"

    monkeypatch.setattr(web, "launch", lambda output, mode, topic, live_arxiv: None)
    web.revise_run(root, "method", "换一个更强基线并提高预算", True, "deep")
    brief = json.loads((root / "brief.json").read_text(encoding="utf-8"))
    assert brief["budget_preset"] == "deep"
    plan = json.loads((root / "resume_plan.json").read_text(encoding="utf-8"))
    assert plan["start_from"] == "method"

    summary = ResearchOrchestrator(Config(topic=topic, mode="offline", timeout=30),
                                   root).run(resume=True, start_from="method")
    assert summary["status"] == "complete"
    assert "ideation" in summary["completed_stages"]
    assert (root / "paper.md").is_file()


def test_web_literature_summary_and_scope_labels():
    papers = [{"cite_key": "a", "source_db": "openalex_zh", "reading_scope": "full_text_excerpt"},
              {"cite_key": "b", "source_db": "arxiv"}]
    summary = web.literature_summary(papers, {"accepted": 1})
    assert summary["total"] == 2 and summary["by_source"]["openalex_zh"] == 1
    assert summary["accepted"] == 1
    page = Path(web.__file__).read_text(encoding="utf-8")
    for label in ("仅摘要", "PDF 全文摘录", "OpenAlex 中文", "文献来源分布"):
        assert label in page