from sci_agent.config import Config
from sci_agent.dataset import build_dataset
from sci_agent.explorer import Explorer
from sci_agent.llm import DemoScriptedLLM
from sci_agent.sandbox import execute
from sci_agent.skills import Skills
from sci_agent.tree import SolutionTree


def test_split_and_debug(tmp_path):
    dataset = build_dataset(tmp_path / "dataset", "moons")
    splits = [set(dataset.load(name)["row_id"]) for name in ("train", "diag_dev", "select_dev", "test")]
    assert sum(map(len, splits)) == len(set.union(*splits))
    tree = SolutionTree(tmp_path)
    node = Explorer(Config(), DemoScriptedLLM(), Skills(tmp_path), dataset, tree).draft()
    broken, fixed = tree.nodes
    assert broken.status == "failed" and broken.operator == "draft"
    assert "AttributeError" in (tmp_path / "executions/n001/diag_dev/stderr.txt").read_text()
    assert node is fixed and fixed.parent_id == broken.node_id
    assert fixed.operator == "debug" and fixed.status == "ok"
    assert "predictt" in fixed.code_diff
    script = tmp_path / "syntax.py"
    script.write_text("def broken(:\n")
    result = execute(script, dataset, "diag_dev", tmp_path / "syntax", 30)
    assert result.returncode and "SyntaxError" in result.stderr
