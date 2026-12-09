import json
from pathlib import Path

from .analysis import analyze_results
from .bfts import ExperimentManager, load_budgets
from .llm import OfflineMockLLM, OpenAICompatibleLLM
from .ideation import IdeationAgent
from .literature import review_literature
from .method import design_method
from .reviewer import ReviewerAgent
from .skills import Skills
from .tree import dump
from .writeup import WriteupAgent


class ResearchOrchestrator:
    def __init__(self, config, output, llm=None):
        self.config = config
        self.output = Path(output).resolve()
        self.llm = llm

    def run(self, *, reserved=False):
        config = self.config
        topic = config.topic.strip()
        if not topic:
            raise ValueError("A nonempty research topic is required")
        budgets = load_budgets(config.stage_budgets)
        if reserved:
            if not self.output.is_dir() or any(entry.name != "console.log" for entry in self.output.iterdir()):
                raise FileExistsError(self.output)
        else:
            self.output.mkdir(parents=True, exist_ok=True)
        summary = {"status": "running", "topic": topic, "mode": config.mode,
                   "completed_stages": []}
        summary_path = self.output / "run_summary.json"

        def progress(stage):
            summary["stage"] = stage
            dump(summary_path, summary)

        def complete_stage(stage):
            if stage not in summary["completed_stages"]:
                summary["completed_stages"].append(stage)
            progress(stage)

        progress("ideation")
        try:
            llm = self.llm
            if llm is None:
                llm = (OpenAICompatibleLLM(config, self.output) if config.mode == "live"
                       else OfflineMockLLM(self.output))
            skills = Skills(self.output)
            papers, idea = IdeationAgent(llm, skills, self.output).run(
                topic, live=config.mode == "live" or config.live_arxiv,
                literature_file=config.literature_file,
            )
            summary["paper_count"] = len(papers)
            summary["agent_axis"] = idea["agent_axis"]
            complete_stage("ideation")
            progress("literature")
            literature = review_literature(
                llm, skills, self.output, topic, papers,
                source=idea["literature_source"],
            )
            summary["literature"] = {
                "paper_count": literature["paper_count"],
                "accepted": literature["accepted"],
                "verified": literature["verified"],
            }
            complete_stage("literature")
            progress("method")
            method_spec = design_method(llm, skills, self.output, idea, papers)
            summary["method_steps"] = len(method_spec["steps"])
            complete_stage("method")
            progress("experiments")
            manager = ExperimentManager(llm, skills, self.output, config.timeout, budgets)
            results, figures, champion = manager.run(idea)
            summary.update(champion=champion, primary_metric=results["primary_metric"])
            complete_stage("experiments")
            progress("analysis")
            analysis = analyze_results(llm, skills, self.output, idea, method_spec, results)
            summary["analysis_findings"] = len(analysis["findings"])
            complete_stage("analysis")
            progress("writing")
            tree = json.loads((self.output / "bfts_tree.json").read_text(encoding="utf-8"))
            writer = WriteupAgent(llm, skills, self.output)
            manuscript = writer.write(idea, papers, tree, results, figures,
                                      method_spec=method_spec, analysis=analysis)
            complete_stage("writing")
            progress("review")
            reviewer = ReviewerAgent(llm, skills, self.output)
            review = reviewer.review(manuscript, papers, results, figures, round_number=1)
            revised = writer.refine(manuscript, review["Weaknesses"], round_number=1)
            review_v2 = reviewer.review(revised, papers, results, figures, round_number=2)
            decision = str(review_v2.get("decision", ""))
            clean_accept = decision.casefold().startswith("accept")
            if review_v2.get("Weaknesses") and not clean_accept:
                revised = writer.refine(revised, review_v2["Weaknesses"], round_number=2)
            hard_reject = "reject" in decision.casefold() and "borderline" not in decision.casefold()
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
            complete_stage("review")
        except Exception as exc:
            degraded = "writing" in summary["completed_stages"] and not config.strict
            if degraded:
                summary.update(status="degraded", failed_stage=summary.get("stage"),
                               error=str(exc))
                dump(summary_path, summary)
                return summary
            dump(summary_path, {**summary, "status": "failed", "error": str(exc)})
            raise
        summary["status"] = "needs_revision" if summary.get("quality_gate") == "blocked" else "complete"
        complete_stage("complete")
        return summary
