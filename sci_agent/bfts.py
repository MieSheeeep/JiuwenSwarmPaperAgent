"""Progressive experiment search with explicit draft, repair and improvement decisions."""

import json
import math
import shutil
from dataclasses import dataclass
from pathlib import Path

from .context_budget import trim_idea, trim_nodes, trim_stderr
from .plotting import plot_tree
from .sandbox import execute
from .tree import SolutionTree


@dataclass(frozen=True)
class StageBudget:
    max_steps: int
    num_drafts: int
    max_debug_depth: int = 2

    def __post_init__(self):
        if (any(type(value) is not int for value in vars(self).values())
                or not 1 <= self.num_drafts <= self.max_steps or self.max_debug_depth < 0):
            raise ValueError("Invalid BFTS stage budget")


STAGES = {
    "initial_impl": StageBudget(5, 1),
    "baseline_tuning": StageBudget(3, 2),
    "creative_research": StageBudget(4, 2),
    "ablation_and_plotting": StageBudget(3, 1),
}


def load_budgets(path):
    if path is None:
        return {}
    config = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.keys() - STAGES.keys():
        raise ValueError("Stage budgets must map known stage names to budget objects")
    budgets = {}
    for stage, override in config.items():
        if not isinstance(override, dict) or override.keys() - vars(STAGES[stage]).keys():
            raise ValueError(f"Invalid budget fields for {stage}")
        budgets[stage] = StageBudget(**{**vars(STAGES[stage]), **override})
    return budgets


class BestFirstTreeSearch:
    def __init__(self, tree, stage, budget, seed=None, selection_policy="best_first"):
        self.tree = tree
        self.stage = stage
        self.budget = budget
        self.seed = seed
        self.selection_policy = selection_policy if selection_policy in {"best_first", "ucb_explore"} else "best_first"

    @property
    def nodes(self):
        return [node for node in self.tree.nodes if node.stage == self.stage]

    @staticmethod
    def _signed_metric(node):
        return node.primary_metric["value"] * (1 if node.primary_metric["direction"] == "max" else -1)

    def best(self):
        valid = [node for node in self.nodes if node.status == "ok"]
        return max(valid, key=self._signed_metric, default=None)

    def _select_improve_parent(self):
        valid = [node for node in self.nodes if node.status == "ok"]
        if not valid:
            return None
        if self.selection_policy != "ucb_explore" or len(valid) == 1:
            return max(valid, key=self._signed_metric)
        values = [self._signed_metric(node) for node in valid]
        lo, hi = min(values), max(values)
        span = hi - lo
        child_counts = {node.node_id: 0 for node in valid}
        for node in self.nodes:
            if node.parent_id in child_counts:
                child_counts[node.parent_id] += 1
        total_visits = sum(count + 1 for count in child_counts.values())

        def ucb_score(node):
            raw = self._signed_metric(node)
            norm = (raw - lo) / span if span > 1e-12 else 0.5
            visits = child_counts[node.node_id] + 1
            return norm + 0.5 * math.sqrt(math.log(total_visits + 1) / visits)

        return max(valid, key=ucb_score)

    def select(self, force_draft=False):
        nodes = self.nodes
        if force_draft:
            return "draft", self.seed
        if sum(node.action == "draft" for node in nodes) < self.budget.num_drafts:
            return "draft", self.seed
        parents = {node.parent_id for node in nodes}
        for node in nodes:
            if (node.status == "buggy" and node.node_id not in parents
                    and node.debug_depth < self.budget.max_debug_depth):
                return "debug", node
        winner = self._select_improve_parent()
        return ("improve", winner) if winner else ("draft", self.seed)


class ExperimentManager:
    def __init__(self, llm, skills, root, timeout, budgets=None, user_brief=None,
                 selection_policy="best_first"):
        self.llm = llm
        self.skills = skills
        self.root = Path(root)
        self.timeout = timeout
        self.user_brief = user_brief or {}
        self.language = self.user_brief.get("language", "en")
        self.selection_policy = (selection_policy if selection_policy in {"best_first", "ucb_explore"}
                                 else "best_first")
        self.budgets = {**STAGES, **(budgets or {})}
        if self.budgets.keys() != STAGES.keys():
            raise ValueError("Unknown experiment stage")
        self.tree = SolutionTree(root)

    def run(self, idea, *, method_spec=None):
        seed = None
        metric = idea["evaluation_metric"]
        for stage, budget in self.budgets.items():
            search = BestFirstTreeSearch(self.tree, stage, budget, seed,
                                         selection_policy=self.selection_policy)
            names = ["bfts_experiment_manager"]
            if stage == "ablation_and_plotting":
                names.append("ablation_and_plotting")
            skill = self.skills.load(stage, *names)
            entry = {"id": stage, "seed": seed.node_id if seed else None,
                     "budget": vars(budget), "selection_policy": self.selection_policy,
                     "status": "running"}
            self.tree.stages.append(entry)
            self.tree.save()
            reason = "budget_exhausted"
            force_draft = False
            for step in range(budget.max_steps):
                action, parent = search.select(force_draft)
                force_draft = False
                payload = {"stage": stage, "step": step, "action": action,
                           "idea": trim_idea(idea),
                           "budget": vars(budget), "metric_contract": metric,
                           "method_spec": method_spec, "user_brief": self.user_brief,
                           "nodes": trim_nodes([self.tree.describe(node)
                                                for node in search.nodes]),
                           "stage_winners": self.tree.stage_winners.copy()}
                if parent:
                    payload["parent"] = self.tree.describe(parent)
                    payload["code"] = (self.root / parent.code_path).read_text(encoding="utf-8")
                    if parent.status == "buggy":
                        meta = parent.attempts[-1]
                        payload["stderr"] = trim_stderr(
                            (self.root / meta["stderr_path"]).read_text(encoding="utf-8"))
                    else:
                        payload["results"] = self._results(parent)
                answer = self.llm.complete("experiment_" + action, skill, payload)
                probe = str(answer.get("probe_decision") or "").strip().casefold()
                if answer.get("action") == "no_go" or probe == "no_go":
                    entry.update(status="pruned", reason="probe_no_go")
                    self.tree.save()
                    raise RuntimeError(f"{stage} pruned by probe no_go. See bfts_tree.json.")
                if answer.get("action") == "stop_stage":
                    can_stop = action == "improve"
                    if can_stop and stage == "creative_research":
                        cur_best = search.best()
                        min_delta = float(idea["evaluation_metric"].get("min_delta", 0.0) or 0.0)
                        if cur_best is None:
                            can_stop = False
                        else:
                            cur_gain = self._gain(cur_best)
                            can_stop = cur_gain >= min_delta if min_delta > 0 else cur_gain > 0
                    if can_stop:
                        reason = "stop_stage"
                        break
                    hint = (
                        "\nCannot stop_stage yet: current creative_research gain has not met min_delta. "
                        "Use remaining budget to generate executable improved code that beats the tuned baseline."
                        if stage == "creative_research" and action == "improve"
                        else "\nThis step requires executable code."
                    )
                    answer = self.llm.complete("experiment_" + action, skill + hint, payload)
                node = self.tree.add(stage, action, parent, answer.get("rationale", ""))
                self._execute(node, answer.get("code"), metric)
                if probe == "pivot":
                    force_draft = True
                if step + 1 >= budget.num_drafts:
                    drafts = [node for node in search.nodes if node.action == "draft"]
                    parents = {node.parent_id for node in search.nodes}
                    debuggable = any(node.status == "buggy" and node.node_id not in parents
                                     and node.debug_depth < budget.max_debug_depth
                                     for node in search.nodes)
                    if (budget.num_drafts > 1 and len(drafts) >= budget.num_drafts
                            and search.best() is None and not debuggable):
                        entry.update(status="pruned", reason="initial_drafts_failed")
                        self.tree.save()
                        raise RuntimeError(f"{stage} pruned: no working draft. See bfts_tree.json.")
                    if stage == "initial_impl" and search.best():
                        reason = "working_prototype"
                        break

            winner = search.best()
            if winner is None:
                entry["status"] = "failed"
                self.tree.save()
                raise RuntimeError(f"{stage} exhausted its budget without a valid node. See bfts_tree.json.")
            if stage == "creative_research":
                gain = self._gain(winner)
                min_delta = float(idea["evaluation_metric"].get("min_delta", 0.0) or 0.0)
                met = gain >= min_delta if min_delta > 0 else gain > 0
                if not met:
                    entry.update(status="pruned", reason="min_delta_not_met")
                    self.tree.save()
                    raise RuntimeError(
                        f"{stage} pruned: gain {gain:.6f} did not meet min_delta {min_delta}."
                        " See bfts_tree.json.")
            seed = winner
            metric = winner.primary_metric
            self.tree.stage_winners[stage] = winner.node_id
            entry.update(status="complete", reason=reason, stage_best_node=winner.node_id)
            self.tree.save()

        shutil.copyfile(self.root / seed.result_path, self.root / "results.json")
        (self.root / "figures").mkdir(parents=True, exist_ok=True)
        for name in seed.figures:
            source = self.root / name
            shutil.copyfile(source, self.root / "figures" / source.name)
        tree_plot = self.root / "figures/search_tree.png"
        plot_tree(tree_plot, self.tree, language=self.language)
        figures = [f"figures/{Path(name).name}" for name in seed.figures]
        return self._results(seed), [*figures, "figures/search_tree.png"], seed.node_id

    def _gain(self, winner):
        baseline_id = self.tree.stage_winners.get("baseline_tuning")
        baseline = next((node for node in self.tree.nodes if node.node_id == baseline_id), None)
        if baseline is None or not baseline.primary_metric or not winner.primary_metric:
            raise RuntimeError("Creative gain requires a baseline_tuning winner")
        if winner.primary_metric["direction"] == "max":
            return winner.primary_metric["value"] - baseline.primary_metric["value"]
        return baseline.primary_metric["value"] - winner.primary_metric["value"]

    def _results(self, node):
        return json.loads((self.root / node.result_path).read_text(encoding="utf-8"))

    def _execute(self, node, code, metric):
        code = code.rstrip() + "\n" if isinstance(code, str) else ""
        self.tree.record_code(node, code)
        output = self.root / "executions" / node.node_id
        result = execute(self.root / node.code_path, output, self.timeout,
                         expected_metric=metric, final_stage=node.stage == "ablation_and_plotting")
        node.attempts.append({
            "returncode": result.returncode, "runtime_sec": result.runtime_sec,
            "stderr_path": (output / "stderr.txt").relative_to(self.root).as_posix(),
        })
        node.status = "buggy" if result.returncode else "ok"
        if node.status == "ok":
            node.primary_metric = result.results["primary_metric"]
            node.result_path = (output / "results.json").relative_to(self.root).as_posix()
            node.figures = [path.relative_to(self.root).as_posix() for path in result.figures]
        self.tree.save()
