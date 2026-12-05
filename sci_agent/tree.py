import hashlib
import json
from dataclasses import asdict, dataclass, field
from difflib import unified_diff
from pathlib import Path


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def diff(before, after, source, target):
    return "\n".join(unified_diff(before.splitlines(), after.splitlines(),
                                  fromfile=source, tofile=target, lineterm=""))


@dataclass
class SolutionNode:
    node_id: str
    parent_id: str | None
    code_path: str
    diagnosis: dict
    code_sha256: str = ""
    code_diff: str = ""
    attempts: list = field(default_factory=list)
    status: str = "pending"
    primary_metric: dict | None = None
    result_path: str | None = None
    figures: list = field(default_factory=list)


class SolutionTree:
    def __init__(self, root):
        self.root = Path(root)
        self.nodes = []
        self.champion = None
        self.comparison = None

    def add(self, version, *, parent=None, diagnosis=None):
        node = SolutionNode(version, parent.node_id if parent else None,
                            f"scripts/exp_{version}.py", diagnosis or {})
        self.nodes.append(node)
        self.save()
        return node

    def record_code(self, node, code):
        path = self.root / node.code_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8", newline="\n")
        node.code_sha256 = file_hash(path)
        parent = next((entry for entry in self.nodes if entry.node_id == node.parent_id), None)
        if parent:
            before = (self.root / parent.code_path).read_text(encoding="utf-8")
            node.code_diff = diff(before, code, parent.code_path, node.code_path)
        self.save()

    def select(self):
        v1, v2 = self.nodes
        original, evolved = v1.primary_metric, v2.primary_metric
        winner = v1
        comparable = v2.status == "ok" and all(
            original.get(key) == evolved.get(key) for key in ("name", "direction", "benchmark")
        )
        delta = None
        if comparable:
            delta = evolved["value"] - original["value"]
            if (delta > 0 and original["direction"] == "max") or (
                delta < 0 and original["direction"] == "min"
            ):
                winner = v2
            reason = "Improved primary metric" if winner is v2 else "Parent tied or performed better"
        else:
            reason = ("Iteration failed validation" if v2.status != "ok"
                      else "Primary metric or benchmark changed")
        self.champion = winner.node_id
        self.comparison = {"comparable": comparable, "v1": original, "v2": evolved,
                           "delta_v2_minus_v1": delta, "reason": reason}
        self.save()
        return winner

    def save(self):
        dump(self.root / "evolution_tree.json", {
            "champion": self.champion, "comparison": self.comparison,
            "nodes": [asdict(node) for node in self.nodes],
        })
