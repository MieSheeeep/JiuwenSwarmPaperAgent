from pathlib import Path

from .experimenter import Experimenter
from .llm import OfflineMockLLM, OpenAICompatibleLLM
from .researcher import Researcher
from .skills import Skills
from .tree import dump
from .writer import Writer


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

        progress("research")
        try:
            llm = self.llm
            if llm is None:
                llm = (OpenAICompatibleLLM(config, self.output) if config.mode == "live"
                       else OfflineMockLLM(self.output))
            skills = Skills(self.output)
            papers, proposal = Researcher(llm, skills, self.output).run(
                topic, live=config.mode == "live" or config.live_arxiv,
                literature_file=config.literature_file,
            )
            summary["paper_count"] = len(papers)
            progress("experiments")
            results, figures, champion = Experimenter(llm, skills, self.output, config.timeout).run(proposal)
            summary.update(champion=champion, primary_metric=results["primary_metric"])
            progress("writing")
            Writer(llm, skills, self.output).write(proposal, papers, results, figures)
        except Exception as exc:
            dump(summary_path, {**summary, "status": "failed", "error": str(exc)})
            raise
        summary["status"] = "complete"
        progress("complete")
        return summary
