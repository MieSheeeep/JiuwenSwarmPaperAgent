import hashlib
import json
from dataclasses import asdict, dataclass, field
from difflib import unified_diff
from pathlib import Path
from time import sleep


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                         encoding="utf-8")
    for attempt in range(5):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            sleep(0.05 * (attempt + 1))


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def diff(before, after, source, target):
    return "\n".join(unified_diff(before.splitlines(), after.splitlines(),
                                  fromfile=source, tofile=target, lineterm=""))


@dataclass
class SolutionNode:
    node_id: str
    stage: str
    action: str
    parent_id: str | None
    code_path: str
    rationale: str
    debug_depth: int = 0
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
        self.index = {}
        self.stages = []
        self.stage_winners = {}

    def add(self, stage, action, parent=None, rationale=""):
        key = f"n{len(self.nodes) + 1:03}"
        node = SolutionNode(key, stage, action, parent.node_id if parent else None,
                            f"scripts/exp_{key}.py", rationale,
                            parent.debug_depth + 1 if action == "debug" else 0)
        self.nodes.append(node)
        self.index[key] = node
        self.save()
        return node

    def record_code(self, node, code):
        path = self.root / node.code_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8", newline="\n")
        node.code_sha256 = file_hash(path)
        if node.parent_id:
            parent = self.index[node.parent_id]
            before = (self.root / parent.code_path).read_text(encoding="utf-8")
            node.code_diff = diff(before, code, parent.code_path, node.code_path)
        self.save()

    @staticmethod
    def describe(node):
        return {key: getattr(node, key) for key in ("node_id", "parent_id", "stage", "action",
                                                    "status", "primary_metric", "rationale")}

    def save(self):
        path = []
        champion = next(reversed(self.stage_winners.values()), None)
        key = champion
        while key:
            path.append(key)
            key = self.index[key].parent_id
        dump(self.root / "bfts_tree.json", {
            "champion": champion, "stages": self.stages, "stage_winners": self.stage_winners,
            "best_path": path[::-1], "nodes": [asdict(node) for node in self.nodes],
        })
