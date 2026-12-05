import json

from .tree import dump


class Diagnostician:
    def __init__(self, llm, skills, tree):
        self.llm = llm
        self.skills = skills
        self.tree = tree

    def diagnose(self, node):
        skill = self.skills.load("diagnose", "failure_diagnosis")
        cases_path = self.tree.root / "executions" / node.node_id / "diag_dev/error_cases.json"
        cases = json.loads(cases_path.read_text(encoding="utf-8"))
        ranking = sorted(({"slice": name, **stats} for name, stats in node.error_slices.items()
                          if stats["error_rate"] is not None),
                         key=lambda row: (-row["error_rate"], -row["n"], row["slice"]))
        # Evenly spread exemplars preserve coverage when many cases fail.
        step = max(1, (len(cases) + 23) // 24)
        evidence = {"generation": node.generation, "metrics": node.diag_metrics,
                    "ranked_slices": ranking, "examples": cases[::step]}
        report = self.llm.complete("diagnose", skill, evidence)
        diagnosis = {"source_node": node.node_id, "evidence": evidence, "assessment": report}
        dump(self.tree.root / "diagnosis" / f"{node.node_id}.json", diagnosis)
        return diagnosis, skill

    def select(self, candidates):
        eligible = [node for node in candidates if node.select_metrics]
        if not eligible or not candidates[0].select_metrics:
            raise RuntimeError("Selection requires a successfully scored baseline")
        champion = min(eligible, key=lambda node: (-node.select_metrics["accuracy"], node.node_id))
        self.tree.code(champion)
        self.tree.champion = {"node_id": champion.node_id, "code_sha256": champion.code_sha256,
                              "rule": "Highest select_dev accuracy, then earliest node ID",
                              "baseline_node_id": candidates[0].node_id,
                              "baseline_code_sha256": candidates[0].code_sha256}
        self.tree.save()
        return champion
