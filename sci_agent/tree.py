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
    operator: str
    generation: int
    hypothesis: dict
    diagnosis: dict
    code_path: str
    code_sha256: str
    code_diff: str
    status: str = "pending"
    diag_metrics: dict = field(default_factory=dict)
    select_metrics: dict = field(default_factory=dict)
    test_metrics: dict = field(default_factory=dict)
    error_slices: dict = field(default_factory=dict)
    runtime_sec: float = 0.0


class SolutionTree:
    def __init__(self, root):
        self.root = Path(root)
        self.nodes = []
        self.champion = None

    def add(self, operator, generation, code, hypothesis, diagnosis, parent=None):
        node_id = f"n{len(self.nodes) + 1:03}"
        relative = f"scripts/{node_id}.py"
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code.rstrip() + "\n", encoding="utf-8")
        previous = self.code(parent) if parent else ""
        node = SolutionNode(node_id, parent.node_id if parent else None, operator,
                            generation, hypothesis, diagnosis, relative, file_hash(path),
                            diff(previous, code, parent.code_path if parent else "/dev/null", relative))
        self.nodes.append(node)
        self.save()
        return node

    def code(self, node):
        path = self.root / node.code_path
        if file_hash(path) != node.code_sha256:
            raise RuntimeError(f"Experiment code changed: {node.node_id}")
        return path.read_text(encoding="utf-8")

    def save(self):
        dump(self.root / "evolution_tree.json",
             {"champion": self.champion, "nodes": [asdict(node) for node in self.nodes]})
