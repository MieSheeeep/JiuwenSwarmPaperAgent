import hashlib
import json
import subprocess
import sys

from sci_agent.config import Config
from sci_agent.llm import DemoScriptedLLM
from sci_agent.orchestrator import ResearchOrchestrator


def test_demo_cli(tmp_path):
    out = tmp_path / "demo"
    subprocess.run([sys.executable, "-m", "sci_agent", "run", "--mode", "demo",
                    "--output", str(out)], check=True, timeout=150)
    tree = json.loads((out / "evolution_tree.json").read_text())
    versions = [node for node in tree["nodes"] if node["status"] == "ok"]
    assert [node["generation"] for node in versions] == [1, 2, 3]
    scores = [node["select_metrics"]["accuracy"] for node in versions]
    assert scores[0] < scores[1] < scores[2]
    assert versions[-1]["error_slices"]["overlap_x"]["error_rate"] < versions[0]["error_slices"]["overlap_x"]["error_rate"]
    assert [node["generation"] for node in versions if node["test_metrics"]] == [1, 3]
    assert tree["champion"]["code_sha256"] == versions[-1]["code_sha256"]
    assert not (out / "executions" / versions[1]["node_id"] / "test").exists()
    manifest = json.loads((out / "dataset/dataset_manifest.json").read_text())
    for split, entry in manifest["splits"].items():
        assert hashlib.sha256((out / "dataset" / (split + ".npz")).read_bytes()).hexdigest() == entry["sha256"]
    for name in ("evolution_curve", "error_slice_recovery"):
        assert (out / "figures" / (name + ".png")).read_bytes().startswith(b"\x89PNG")
    for name in ("paper.md", "paper.tex", "cold_review.json", "revision_diff.json"):
        assert (out / name).stat().st_size


def test_cold_review_has_fresh_context(tmp_path):
    class RecordingBackend(DemoScriptedLLM):
        def complete(self, stage, skill, payload):
            if stage == "cold_review":
                assert set(payload) == {"manuscript", "evidence"}
                assert "private_scratchpad" not in json.dumps(payload)
            if stage == "write":
                payload["private_scratchpad"] = "writer-only"
            return super().complete(stage, skill, payload)

    out = tmp_path / "review"
    ResearchOrchestrator(Config(max_rounds=1), out, RecordingBackend()).run()
    change = json.loads((out / "revision_diff.json").read_text())
    assert change["diff"] and change["before_sha256"] != change["after_sha256"]
    assert change["after_sha256"] == hashlib.sha256((out / "paper.md").read_bytes()).hexdigest()
