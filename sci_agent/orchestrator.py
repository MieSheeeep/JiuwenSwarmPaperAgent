import json
from pathlib import Path

from .bfts import ExperimentManager, load_budgets
from .llm import OfflineMockLLM, OpenAICompatibleLLM
from .ideation import IdeationAgent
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
            self.output.mkdir(parents=True)
        summary = {"status": "running", "topic": topic, "mode": config.mode}
        summary_path = self.output / "run_summary.json"

        def progress(stage):
            summary["stage"] = stage
            dump(summary_path, summary)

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
            progress("experiments")
            manager = ExperimentManager(llm, skills, self.output, config.timeout, budgets)
            results, figures, champion = manager.run(idea)
            summary.update(champion=champion, primary_metric=results["primary_metric"])
            progress("writing")
            tree = json.loads((self.output / "bfts_tree.json").read_text(encoding="utf-8"))
            writer = WriteupAgent(llm, skills, self.output)
            manuscript = writer.write(idea, papers, tree, results, figures)
            progress("review")
            reviewer = ReviewerAgent(llm, skills, self.output)
            review = reviewer.review(manuscript, papers, results, figures, round_number=1)
            revised = writer.refine(manuscript, review["Weaknesses"])
            reviewer.review(revised, papers, results, figures, round_number=2)
            summary["pdf_status"] = writer.compile(config.compile_pdf, config.timeout)
        except Exception as exc:
            dump(summary_path, {**summary, "status": "failed", "error": str(exc)})
            raise
        summary["status"] = "complete"
        progress("complete")
        return summary
