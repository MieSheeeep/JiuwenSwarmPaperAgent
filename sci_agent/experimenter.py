import shutil
from pathlib import Path

from .sandbox import execute
from .tree import SolutionTree


class Experimenter:
    def __init__(self, llm, skills, root, timeout):
        self.llm = llm
        self.skills = skills
        self.root = Path(root)
        self.timeout = timeout
        self.tree = SolutionTree(root)

    def run(self, proposal):
        draft = "draft_experiment"
        skill = self.skills.load(draft, "experiment_coding")
        v1 = self.tree.add("v1")
        original = self._execute(v1, self.llm.complete(draft, skill, {"proposal": proposal}), proposal)
        if original is None:
            raise RuntimeError("v1 failed after two debug attempts. See executions/v1 stderr logs.")

        diagnose = "diagnose_experiment"
        skill = self.skills.load(diagnose, "failure_diagnosis")
        diagnosis = self.llm.complete(diagnose, skill, {"proposal": proposal, "results": original.results})
        for key in ("cause", "improvement", "prediction", "confound"):
            if not isinstance(diagnosis.get(key), str) or not diagnosis[key].strip():
                raise ValueError(f"Experiment diagnosis requires {key}")
        improve = "evolve_experiment"
        skill = self.skills.load(improve, "experiment_coding", "failure_diagnosis")
        v2 = self.tree.add("v2", parent=v1, diagnosis=diagnosis)
        evolved = self._execute(v2, self.llm.complete(improve, skill, {
            "proposal": proposal, "diagnosis": diagnosis, "results": original.results,
            "code": (self.root / v1.code_path).read_text(encoding="utf-8"),
        }), proposal)

        winner = self.tree.select()
        result = evolved if winner is v2 else original
        shutil.copyfile(self.root / winner.result_path, self.root / "results.json")
        figures_dir = self.root / "figures"
        figures_dir.mkdir()
        for figure in result.figures:
            shutil.copyfile(figure, figures_dir / figure.name)
        return result.results, [f"figures/{figure.name}" for figure in result.figures], winner.node_id

    def _execute(self, node, answer, proposal):
        for attempt in range(1, 4):
            code = answer.get("code")
            if not isinstance(code, str) or not code.strip():
                code = ""
            code = code.rstrip() + "\n"
            self.tree.record_code(node, code)
            output = self.root / "executions" / node.node_id / f"attempt_{attempt}"
            result = execute(self.root / node.code_path, output, self.timeout)
            snapshot = output / "script.py"
            snapshot.write_text(code, encoding="utf-8", newline="\n")
            node.attempts.append({
                "number": attempt, "returncode": result.returncode, "runtime_sec": result.runtime_sec,
                "code_path": snapshot.relative_to(self.root).as_posix(),
                "code_sha256": node.code_sha256,
                "stderr_path": (output / "stderr.txt").relative_to(self.root).as_posix(),
            })
            if result.returncode == 0:
                node.status = "ok"
                node.primary_metric = result.results["primary_metric"]
                node.result_path = (output / "results.json").relative_to(self.root).as_posix()
                node.figures = [path.relative_to(self.root).as_posix() for path in result.figures]
                self.tree.save()
                return result
            self.tree.save()
            if attempt < 3:
                stage = "debug_experiment"
                skill = self.skills.load(stage, "experiment_coding")
                answer = self.llm.complete(stage, skill, {
                    "proposal": proposal, "version": node.node_id, "code": code,
                    "stderr": result.stderr[-12000:], "returncode": result.returncode,
                })
        node.status = "failed"
        self.tree.save()
        return None
