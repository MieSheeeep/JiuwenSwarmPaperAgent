from .sandbox import execute


SCRIPT_CONTRACT = """
Return a JSON object with the full runnable script in the code field. Use local NumPy
and scikit-learn. Load x and y from the training NPZ in SCI_TRAIN, load x from
the feature-only NPZ in SCI_EVAL, and use np.save to write binary predictions to
SCI_PREDICTIONS. Fit only on training data. Use the provided arrays and fixed seeds.
The evaluator creates metrics.json and diagnostic errors from your predictions.
"""


class Explorer:
    def __init__(self, config, llm, skills, dataset, tree):
        self.config = config
        self.llm = llm
        self.skills = skills
        self.dataset = dataset
        self.tree = tree

    def draft(self):
        skill = self.skills.load("hypothesis", "hypothesis_generation")
        hypothesis = self.llm.complete("hypothesis", skill, {
            "topic": self.config.topic, "dataset": self.dataset.name,
            "features": ["moon_x", "moon_y", "wide_noise"],
            "benchmark": "Seeded two-moons classification with a wide nuisance feature",
        })
        return self._generate("draft", 1, hypothesis, {}, skill)

    def improve(self, parent, diagnosis, skill):
        return self._generate("improve", parent.generation + 1, parent.hypothesis,
                              diagnosis, skill, parent)

    def _generate(self, operator, generation, hypothesis, diagnosis, skill, parent=None):
        payload = {"generation": generation, "hypothesis": hypothesis, "diagnosis": diagnosis}
        if parent:
            payload["parent_code"] = self.tree.code(parent)
        code = self.llm.complete(operator, SCRIPT_CONTRACT + skill, payload)["code"]
        node = self.tree.add(operator, generation, code, hypothesis, diagnosis, parent)
        for attempt in range(3):
            result = self.evaluate(node, "diag_dev")
            if result.returncode == 0:
                node.status = "ok"
                self.tree.save()
                return node
            node.status = "failed"
            self.tree.save()
            if attempt < 2:
                code = self.llm.complete("debug", SCRIPT_CONTRACT, {
                    "generation": generation, "code": self.tree.code(node),
                    "stderr": result.stderr[-8000:],
                })["code"]
                node = self.tree.add("debug", generation, code, hypothesis, diagnosis, node)
        return None

    def evaluate(self, node, split):
        self.tree.code(node)
        result = execute(self.tree.root / node.code_path, self.dataset, split,
                         self.tree.root / "executions" / node.node_id / split,
                         self.config.timeout, node.node_id)
        self.tree.code(node)
        node.runtime_sec += result.runtime_sec
        if split == "diag_dev":
            node.diag_metrics = result.metrics
            node.error_slices = result.error_slices
        elif split == "select_dev":
            node.select_metrics = result.metrics
        elif split == "test":
            node.test_metrics = result.metrics
        self.tree.save()
        return result
