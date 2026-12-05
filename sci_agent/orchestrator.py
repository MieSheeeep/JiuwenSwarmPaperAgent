from pathlib import Path

from .dataset import build_dataset
from .diagnostician import Diagnostician
from .explorer import Explorer
from .llm import DemoScriptedLLM, OpenAICompatibleLLM
from .skills import Skills
from .tree import SolutionTree, dump
from .writer import Writer


class ResearchOrchestrator:
    def __init__(self, config, output, llm=None):
        self.config = config
        self.output = Path(output).resolve()
        self.llm = llm

    def run(self, *, reserved=False):
        if reserved:
            if not self.output.is_dir() or any(
                entry.name != "console.log" for entry in self.output.iterdir()
            ):
                raise FileExistsError(self.output)
        else:
            self.output.mkdir(parents=True)
        summary = {"status": "running", "topic": self.config.topic, "mode": self.config.mode}
        summary_path = self.output / "run_summary.json"
        dump(summary_path, summary)
        try:
            self._run(summary)
        except Exception as exc:
            dump(summary_path, {**summary, "status": "failed", "error": str(exc)})
            raise
        summary["status"] = "complete"
        dump(summary_path, summary)
        return summary

    def _run(self, summary):
        config = self.config
        llm = self.llm or (DemoScriptedLLM() if config.mode == "demo"
                           else OpenAICompatibleLLM(config, self.output))
        skills = Skills(self.output)
        tree = SolutionTree(self.output)
        dataset = build_dataset(self.output / "dataset", config.dataset)
        explorer = Explorer(config, llm, skills, dataset, tree)
        diagnostician = Diagnostician(llm, skills, tree)
        baseline = explorer.draft()
        if baseline is None:
            raise RuntimeError("Draft failed after two debug attempts")
        candidates = [baseline]
        (self.output / "diagnosis").mkdir()
        for _ in range(1, config.max_rounds):
            parent = candidates[-1]
            diagnosis, skill = diagnostician.diagnose(parent)
            candidate = explorer.improve(parent, diagnosis, skill)
            if candidate is None:
                break
            candidates.append(candidate)
        for candidate in candidates:
            explorer.evaluate(candidate, "select_dev")
        champion = diagnostician.select(candidates)
        finalists = [baseline] if champion is baseline else [baseline, champion]
        dataset.unlock_test(node.node_id for node in finalists)
        for node in finalists:
            if explorer.evaluate(node, "test").returncode:
                raise RuntimeError(f"Frozen test evaluation failed for {node.node_id}")
        dataset.archive_splits()
        Writer(config, llm, skills, tree).write(candidates, baseline, champion)
        summary.update(champion=tree.champion, dataset=config.dataset,
                       baseline_test=baseline.test_metrics, champion_test=champion.test_metrics,
                       generations=len(candidates))
