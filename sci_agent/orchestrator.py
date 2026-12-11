import json
from dataclasses import replace
from pathlib import Path

from .analysis import analyze_results
from .bfts import ExperimentManager, load_budgets
from .context_budget import resolve_language
from .control import (LEGACY_STAGES, STAGE_TO_START, RunCancelled, RunPaused,
                      apply_preset, brief_payload, check_control, load_brief,
                      save_brief, validate_stage_budgets, write_json)
from .events import EventBus, STAGE_PROGRESS
from .ideation import IdeationAgent
from .jiuwen_runtime import run_stage_workflow, runtime_capabilities
from .literature import filter_literature, review_literature
from .llm import OfflineMockLLM, OpenAICompatibleLLM
from .method import design_method
from .reviewer import ReviewerAgent, is_accepted_decision, is_hard_reject
from .skills import Skills
from .tree import dump
from .writeup import SECTION_TITLES_ZH, WriteupAgent

LEGACY_TO_FIVE = {
    "ideation": "topic_breakdown", "literature": "literature", "method": "method",
    "experiments": "method", "analysis": "analysis", "writing": "writing", "review": "writing",
}
RESERVED_ALLOWED = {"console.log", "brief.json", "control.json", "stage_budgets.json",
                    "events.jsonl"}


class ResearchOrchestrator:
    def __init__(self, config, output, llm=None):
        self.config = config
        self.output = Path(output).resolve()
        self.llm = llm

    def run(self, *, reserved=False, resume=False, start_from=None, only_stage=None):
        if start_from and start_from not in STAGE_TO_START:
            raise ValueError("start_from must be one of " + ", ".join(STAGE_TO_START))
        if only_stage and only_stage not in STAGE_TO_START:
            raise ValueError("only_stage must be one of " + ", ".join(STAGE_TO_START))
        topic = self.config.topic.strip()
        if not topic:
            raise ValueError("A nonempty research topic is required")
        if reserved and not resume:
            allowed = {entry.name for entry in self.output.iterdir()} if self.output.is_dir() else set()
            if not self.output.is_dir() or allowed - RESERVED_ALLOWED:
                raise FileExistsError(self.output)
        else:
            self.output.mkdir(parents=True, exist_ok=True)
        summary_path = self.output / "run_summary.json"
        previous = {}
        if resume and summary_path.is_file():
            previous = json.loads(summary_path.read_text(encoding="utf-8"))
        completed = set(previous.get("completed_stages") or []) if resume else set()
        if start_from:
            target = STAGE_TO_START[start_from]
            completed = {stage for stage in completed
                         if LEGACY_STAGES.index(stage) < LEGACY_STAGES.index(target)}
        if only_stage:
            completed = {stage for stage in completed if stage != STAGE_TO_START[only_stage]}
        completed.discard("complete")

        brief = load_brief(self.output)
        if not brief.get("topic"):
            brief["topic"] = topic
        save_brief(self.output, brief)
        custom_budgets = brief.get("stage_budgets")
        budget_file = self.output / "stage_budgets.json"
        if custom_budgets and not budget_file.is_file():
            write_json(budget_file, validate_stage_budgets(custom_budgets))
        preset = apply_preset(self.output, brief.get("budget_preset", "standard"))
        resolved_calls = (self.config.max_llm_calls if self.config.max_llm_calls is not None
                          else (brief.get("max_llm_calls") if brief.get("max_llm_calls") is not None
                                else preset["max_llm_calls"]))
        resolved_tokens = (self.config.max_total_tokens if self.config.max_total_tokens is not None
                           else (brief.get("max_total_tokens") if brief.get("max_total_tokens") is not None
                                 else preset["max_total_tokens"]))
        resolved_timeout = (brief.get("experiment_timeout")
                            if isinstance(brief.get("experiment_timeout"), int)
                            and not isinstance(brief.get("experiment_timeout"), bool)
                            else self.config.timeout)
        papers_per_source = (brief.get("papers_per_source")
                             if isinstance(brief.get("papers_per_source"), int)
                             and not isinstance(brief.get("papers_per_source"), bool)
                             else preset["papers_per_source"])
        pdf_fulltext_limit = (brief.get("pdf_fulltext_limit")
                              if isinstance(brief.get("pdf_fulltext_limit"), int)
                              and not isinstance(brief.get("pdf_fulltext_limit"), bool)
                              else preset["pdf_fulltext_limit"])
        pdf_excerpt_chars = (brief.get("pdf_excerpt_chars")
                             if isinstance(brief.get("pdf_excerpt_chars"), int)
                             and not isinstance(brief.get("pdf_excerpt_chars"), bool)
                             else preset["pdf_excerpt_chars"])
        selection_policy = brief.get("selection_policy") or preset["selection_policy"]
        review_ensemble_round2 = (bool(brief["review_ensemble_round2"])
                                  if isinstance(brief.get("review_ensemble_round2"), bool)
                                  else preset["review_ensemble_round2"])
        config = replace(
            self.config,
            timeout=resolved_timeout,
            max_llm_calls=resolved_calls,
            max_total_tokens=resolved_tokens,
            compile_pdf=self.config.compile_pdf or bool(brief.get("compile_pdf")),
            stage_budgets=(self.config.stage_budgets or
                           (Path(preset["stage_budgets"]) if preset["stage_budgets"] else None)),
        )
        self.config = config
        budgets = load_budgets(config.stage_budgets)
        user_brief = brief_payload(brief)
        language = resolve_language(topic, brief)
        user_brief["language"] = language
        bus = EventBus(self.output)

        summary = {"status": "running", "topic": topic, "mode": config.mode,
                   "language": language,
                   "completed_stages": sorted(completed, key=LEGACY_STAGES.index),
                   "five_stage": "topic_breakdown", "progress_pct": 0}

        def progress(legacy_stage, substage=""):
            five = LEGACY_TO_FIVE[legacy_stage]
            summary["stage"] = legacy_stage
            summary["five_stage"] = five
            summary["progress_pct"] = STAGE_PROGRESS[five][0]
            bus.set_stage(five, substage)
            dump(summary_path, summary)

        def complete_stage(legacy_stage, five_stage=None, substage=""):
            if legacy_stage not in summary["completed_stages"]:
                summary["completed_stages"].append(legacy_stage)
                summary["completed_stages"].sort(key=LEGACY_STAGES.index)
            five = five_stage or LEGACY_TO_FIVE[legacy_stage]
            summary["five_stage"] = five
            summary["progress_pct"] = STAGE_PROGRESS[five][1]
            bus.set_stage(five, substage)
            bus.emit("artifact", f"{legacy_stage} 阶段完成", five,
                     progress_pct=STAGE_PROGRESS[five][1])
            dump(summary_path, summary)

        def should_run(stage):
            if only_stage:
                target = STAGE_TO_START[only_stage]
                if target == "method":
                    return stage in {"method", "experiments"}
                if target == "writing":
                    return stage in {"writing", "review"}
                return stage == target
            if stage in completed:
                return False
            if start_from:
                target = STAGE_TO_START[start_from]
                return LEGACY_STAGES.index(stage) >= LEGACY_STAGES.index(target)
            return True

        def load_json(relative):
            return json.loads((self.output / relative).read_text(encoding="utf-8"))

        if resume:
            if "review" in completed and not should_run("review"):
                for key in ("quality_gate", "review_decision", "review_overall", "pdf_status"):
                    if key in previous:
                        summary[key] = previous[key]
                if ("review_decision" not in summary or "review_overall" not in summary):
                    if (self.output / "review/review_v2.json").is_file():
                        review = load_json("review/review_v2.json")
                        summary.setdefault("review_decision", review.get("decision") or review.get("Decision"))
                        summary.setdefault("review_overall", review.get("overall"))
                if "pdf_status" not in summary and (self.output / "pdf_status.json").is_file():
                    summary["pdf_status"] = load_json("pdf_status.json")
                pdf_status = summary.get("pdf_status") or {}
                if pdf_status.get("decision"):
                    summary.setdefault("review_decision", pdf_status["decision"])
                decision = summary.get("review_decision") or ""
                if (previous.get("status") == "needs_revision"
                        or pdf_status.get("status") == "blocked_by_review"
                        or is_hard_reject(decision)):
                    summary["quality_gate"] = "blocked"
                elif decision:
                    summary.setdefault("quality_gate", "accepted" if is_accepted_decision(decision) else "borderline")
            bus.emit("resumed", "从断点继续生成",
                     f"已完成阶段：{', '.join(summary['completed_stages']) or '无'}",
                     progress_pct=summary["progress_pct"])

        progress("ideation")
        try:
            llm = self.llm
            if llm is None:
                llm = (OpenAICompatibleLLM(config, self.output, event_bus=bus)
                       if config.mode == "live" else OfflineMockLLM(self.output, event_bus=bus))
            skills = Skills(self.output)

            checkpoint = lambda stage, substage="": check_control(self.output, stage)
            state: dict = {}

            def _run_ideation():
                if should_run("ideation"):
                    progress("ideation")
                    checkpoint("ideation")
                    sources = brief.get("literature_sources")
                    if not isinstance(sources, list) or not sources:
                        sources = None
                    papers, idea = IdeationAgent(llm, skills, self.output).run(
                        topic, live=config.mode == "live" or config.live_arxiv,
                        literature_file=config.literature_file, brief=brief, sources=sources,
                        papers_per_source=papers_per_source,
                        pdf_fulltext_limit=pdf_fulltext_limit,
                        pdf_excerpt_chars=pdf_excerpt_chars)
                    requested = brief.get("agent_axis", "auto")
                    if requested != "auto":
                        idea["agent_axis"] = requested
                        idea["topic_breakdown"]["agent_axis"] = requested
                        dump(self.output / "idea.json", idea)
                    summary["paper_count"] = len(papers)
                    summary["agent_axis"] = idea["agent_axis"]
                    complete_stage("ideation", "topic_breakdown")
                else:
                    idea = load_json("idea.json")
                    papers = load_json("literature/papers.json")
                    summary["paper_count"] = len(papers)
                    summary["agent_axis"] = idea.get("agent_axis")
                state["idea"] = idea
                state["papers"] = papers

            def _run_literature():
                idea = state["idea"]
                papers = state["papers"]
                if should_run("literature"):
                    progress("literature")
                    checkpoint("literature")
                    literature = review_literature(llm, skills, self.output, topic, papers,
                                                   source=idea["literature_source"],
                                                   language=language)
                    papers, filter_report = filter_literature(
                        literature, papers, protected_keys=idea.get("cite_keys") or (),
                        root=self.output)
                    summary["literature"] = {
                        "paper_count": literature["paper_count"],
                        "accepted": literature["accepted"],
                        "verified": literature["verified"],
                        "kept": len(papers), "dropped": len(filter_report["dropped"]),
                    }
                    complete_stage("literature")
                else:
                    literature = load_json("literature/review.json")
                    filtered = (self.output / "literature/filtered.json")
                    if filtered.is_file():
                        kept = set(json.loads(filtered.read_text(encoding="utf-8")).get("kept") or [])
                        papers = [paper for paper in papers if paper["cite_key"] in kept] or papers
                    summary["literature"] = {
                        "paper_count": literature.get("paper_count", len(papers)),
                        "accepted": literature.get("accepted", 0),
                        "verified": literature.get("verified", 0),
                        "kept": len(papers), "dropped": 0,
                    }
                state["papers"] = papers
                state["literature"] = literature

            def _run_method():
                idea = state["idea"]
                papers = state["papers"]
                literature = state["literature"]
                if should_run("method"):
                    progress("method")
                    checkpoint("method")
                    method_spec = design_method(llm, skills, self.output, idea, papers,
                                                literature, user_brief=user_brief)
                    summary["method_steps"] = len(method_spec["steps"])
                    complete_stage("method")
                else:
                    method_spec = load_json("method_spec.json")
                    summary["method_steps"] = len(method_spec.get("steps", []))
                state["method_spec"] = method_spec

            def _run_experiments():
                idea = state["idea"]
                method_spec = state["method_spec"]
                if should_run("experiments"):
                    progress("experiments", "bfts")
                    checkpoint("experiments")
                    manager = ExperimentManager(llm, skills, self.output, config.timeout,
                                                budgets, user_brief=user_brief,
                                                selection_policy=selection_policy)
                    results, figures, champion = manager.run(idea, method_spec=method_spec)
                    summary.update(champion=champion, primary_metric=results["primary_metric"])
                    complete_stage("experiments", "method")
                else:
                    results = load_json("results.json")
                    tree = load_json("bfts_tree.json")
                    champion = tree.get("champion")
                    figures = sorted(path.name for path in (self.output / "figures").glob("*.png"))
                    summary.update(champion=champion, primary_metric=results.get("primary_metric"))
                state["results"] = results
                state["figures"] = figures

            def _run_analysis():
                idea = state["idea"]
                method_spec = state["method_spec"]
                results = state["results"]
                if should_run("analysis"):
                    progress("analysis")
                    checkpoint("analysis")
                    analysis = analyze_results(llm, skills, self.output, idea, method_spec,
                                               results, user_brief=user_brief)
                    summary["analysis_findings"] = len(analysis["findings"])
                    complete_stage("analysis")
                else:
                    analysis = load_json("analysis.json")
                    summary["analysis_findings"] = len(analysis.get("findings", []))
                state["analysis"] = analysis

            def _run_writing():
                idea = state["idea"]
                papers = state["papers"]
                literature = state["literature"]
                method_spec = state["method_spec"]
                results = state["results"]
                analysis = state["analysis"]
                paper_figures = [
                    f"figures/{Path(f).name}" for f in state["figures"]
                    if Path(f).name != "search_tree.png"
                ]
                state["paper_figures"] = paper_figures
                if should_run("writing"):
                    progress("writing")
                    checkpoint("writing")
                    tree = load_json("bfts_tree.json")
                    writer = WriteupAgent(llm, skills, self.output)
                    manuscript = writer.write(idea, papers, tree, results, paper_figures,
                                              method_spec=method_spec, analysis=analysis,
                                              literature_review=literature,
                                              user_brief=user_brief)
                    complete_stage("writing", "writing")
                else:
                    manuscript = (self.output / "paper.md").read_text(encoding="utf-8")
                    tree = load_json("bfts_tree.json")
                    writer = WriteupAgent(llm, skills, self.output)
                    writer.title = " ".join(idea["title"].split())
                    writer.papers = papers
                    writer.language = language
                    writer.citation_keys = {paper["cite_key"] for paper in papers}
                    writer.context = {
                        "idea": idea, "papers": papers, "results": results,
                        "figures": paper_figures,
                        "stage_winners": tree.get("stage_winners", {}),
                        "method_spec": method_spec, "analysis": analysis,
                        "literature_review": literature, "user_brief": user_brief or {},
                        "language": language,
                    }
                    writer.sections = _sections_from_markdown(manuscript, language)
                state["writer"] = writer
                state["manuscript"] = manuscript

            def _run_review():
                papers = state["papers"]
                results = state["results"]
                paper_figures = state["paper_figures"]
                writer = state["writer"]
                manuscript = state["manuscript"]
                if should_run("review"):
                    progress("review", "review")
                    checkpoint("review")
                    reviewer = ReviewerAgent(llm, skills, self.output)
                    review = reviewer.review(manuscript, papers, results, paper_figures,
                                             round_number=1, language=language)
                    revised = writer.refine(manuscript, review["Weaknesses"], round_number=1)
                    review_v2 = reviewer.review(revised, papers, results, paper_figures,
                                                round_number=2, language=language,
                                                ensemble=review_ensemble_round2)
                    decision = str(review_v2.get("decision", ""))
                    clean_accept = is_accepted_decision(decision)
                    if review_v2.get("Weaknesses") and not clean_accept:
                        revised = writer.refine(revised, review_v2["Weaknesses"], round_number=2)
                    hard_reject = is_hard_reject(decision)
                    summary["review_decision"] = decision
                    summary["review_overall"] = review_v2.get("overall")
                    summary["quality_gate"] = ("blocked" if hard_reject else
                                               "accepted" if clean_accept else "borderline")
                    if hard_reject and config.compile_pdf:
                        summary["pdf_status"] = {"status": "blocked_by_review",
                                                 "decision": decision, "log": "pdf_status.json"}
                        dump(self.output / "pdf_status.json", summary["pdf_status"])
                    else:
                        summary["pdf_status"] = writer.compile(config.compile_pdf, config.timeout)
                    complete_stage("review", "writing")

            wf_record = run_stage_workflow(
                [
                    ("ideation", _run_ideation),
                    ("literature", _run_literature),
                    ("method", _run_method),
                    ("experiments", _run_experiments),
                    ("analysis", _run_analysis),
                    ("writing", _run_writing),
                    ("review", _run_review),
                ],
                run_dir=self.output,
            )
            summary["jiuwen_runtime"] = {
                **runtime_capabilities(),
                "workflow_id": wf_record.get("workflow_id"),
            }
        except RunPaused as exc:
            summary.update(status="paused", paused_stage=exc.stage,
                           progress_pct=summary.get("progress_pct", 0))
            bus.emit("paused", f"已在 {exc.stage} 暂停", "可追加补充要求后继续生成")
            dump(summary_path, summary)
            return summary
        except RunCancelled as exc:
            summary.update(status="cancelled", cancelled_stage=exc.stage)
            bus.emit("paused", f"已取消：{exc.stage}", "已保留全部已落盘产物")
            dump(summary_path, summary)
            return summary
        except Exception as exc:
            degraded = "writing" in summary["completed_stages"] and not config.strict
            if degraded:
                summary.update(status="degraded", failed_stage=summary.get("stage"),
                               error=str(exc))
                bus.emit("error", "运行降级", str(exc))
                dump(summary_path, summary)
                return summary
            bus.emit("error", "运行失败", str(exc))
            dump(summary_path, {**summary, "status": "failed", "error": str(exc),
                                "failed_stage": summary.get("stage"),
                                "five_stage": summary.get("five_stage")})
            raise
        blocked = summary.get("quality_gate") == "blocked"
        summary["status"] = "needs_revision" if blocked else "complete"
        summary["progress_pct"] = 100
        summary["five_stage"] = "analysis"
        bus.emit("complete", "生成完成" if not blocked else "生成完成（需修订）",
                 f"质量门禁：{summary.get('quality_gate', 'unknown')}", progress_pct=100)
        if "complete" not in summary["completed_stages"]:
            summary["completed_stages"].append("complete")
        dump(summary_path, summary)
        return summary


def _sections_from_markdown(manuscript, language="en"):
    sections = {name: "" for name in ("Abstract", "Introduction", "Related Work", "Method",
                                      "Experiments & Results", "Discussion & Limitations",
                                      "Conclusion")}
    titles = ({zh: name for name, zh in SECTION_TITLES_ZH.items()}
              if language == "zh" else {})
    current = None
    for line in manuscript.splitlines():
        if line.startswith("#"):
            title = line.lstrip("#").strip()
            current = title if title in sections else titles.get(title)
        elif current and line.strip():
            sections[current] += line + "\n"
    return sections
