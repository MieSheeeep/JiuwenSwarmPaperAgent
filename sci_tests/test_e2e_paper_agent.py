import io
import json
import subprocess
import sys
from pathlib import Path

from sci_agent.config import Config
from sci_agent.orchestrator import ResearchOrchestrator


TOPIC = "Adaptive telemetry selection for wind turbine fault monitoring"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_open_topic_and_debug(tmp_path):
    from sci_agent.llm import OfflineMockLLM

    class FaultInjection(OfflineMockLLM):
        def complete(self, stage, skill, payload):
            if stage == "cold_review":
                assert set(payload) == {"paper", "papers", "results"}
                assert "writer-only scratchpad" not in payload["paper"]
            answer = super().complete(stage, skill, payload)
            if stage == "draft_experiment":
                answer["code"] = 'raise RuntimeError("injected experiment failure")\n' + answer["code"]
            if stage == "write_section":
                payload["previous_sections"]["scratch"] = "writer-only scratchpad"
            return answer

    root = tmp_path / "run"
    summary = ResearchOrchestrator(Config(topic=TOPIC), root, FaultInjection()).run()
    assert summary["status"] == "complete"
    assert TOPIC in read_json(root / "proposal.json")["title"]
    tree = read_json(root / "evolution_tree.json")
    v1, v2 = tree["nodes"]
    assert [v1["node_id"], v2["node_id"], v2["parent_id"]] == ["v1", "v2", "v1"]
    assert v2["diagnosis"]["improvement"] and v2["code_diff"]
    assert v1["attempts"][0]["returncode"] != 0 and v1["attempts"][1]["returncode"] == 0
    assert "injected experiment failure" in (
        root / v1["attempts"][0]["stderr_path"]).read_text(encoding="utf-8")
    assert (root / "scripts/exp_v1.py").is_file()
    assert (root / "scripts/exp_v2.py").is_file()
    champion = next(node for node in tree["nodes"] if node["node_id"] == tree["champion"])
    results = read_json(root / "results.json")
    assert results == read_json(root / champion["result_path"])
    assert results["main_table"] and results["ablation_table"] and results["failure_analysis"]
    figures = sorted((root / "figures").glob("*.png"))
    assert len(figures) == 2 and all(p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n") for p in figures)
    papers = read_json(root / "literature/papers.json")
    latex = (root / "paper.tex").read_text(encoding="utf-8")
    assert any(r"\cite{" + paper["cite_key"] + "}" in latex for paper in papers)
    assert r"\bibliography{references}" in latex and r"\includegraphics" in latex
    markdown = (root / "paper.md").read_text(encoding="utf-8")
    for section in ("Abstract", "Introduction", "Related Work", "Method", "Experiments & Results",
                    "Discussion & Limitations", "Conclusion"):
        assert f"## {section}" in markdown
    review = read_json(root / "review/cold_review.json")
    assert set(review["scores"]) == {"Novelty", "Soundness", "Experimental Rigor", "Clarity"}
    revision = read_json(root / "review/revision_diff.json")
    assert revision["diff"] and revision["before_sha256"] != revision["after_sha256"]
    assert revision["changed_sections"] == ["Discussion & Limitations"]


def test_cli_requires_a_topic(tmp_path):
    process = subprocess.run([sys.executable, "-m", "sci_agent", "run", "--mode", "offline",
                              "--output", str(tmp_path / "unused")],
                             capture_output=True, text=True, timeout=15)
    assert process.returncode == 2
    assert "required" in process.stderr and "--topic" in process.stderr


def test_sandbox_rejects_missing_artifacts(tmp_path):
    from sci_agent.sandbox import execute

    script = tmp_path / "bare.py"
    script.write_text("print('hello')\n", encoding="utf-8")
    run = tmp_path / "attempt"
    execution = execute(script, run, timeout=15)
    assert execution.returncode == 2
    assert "results.json" in execution.stderr
    assert (run / "stdout.txt").read_text(encoding="utf-8").strip() == "hello"


def test_incomparable_iteration_keeps_parent(tmp_path):
    from sci_agent.tree import SolutionTree

    tree = SolutionTree(Path(tmp_path))
    v1 = tree.add("v1")
    v2 = tree.add("v2", parent=v1)
    v1.primary_metric = {"name": "error", "direction": "min", "value": 0.5}
    v2.primary_metric = {"name": "accuracy", "direction": "max", "value": 0.99}
    v1.status = v2.status = "ok"
    assert tree.select() is v1
    assert read_json(tmp_path / "evolution_tree.json")["comparison"]["comparable"] is False


def test_live_adapter_starts_clean_requests_and_logs_usage(monkeypatch, tmp_path):
    from sci_agent import llm

    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-token")
    monkeypatch.setenv("API_BASE_URL", "https://provider.invalid/v1/")
    monkeypatch.setenv("MODEL_NAME", "test-model")
    requests = []

    def fake_api(request, timeout):
        assert request.full_url == "https://provider.invalid/v1/chat/completions"
        assert request.get_header("Authorization") == "Bearer test-token"
        requests.append(json.loads(request.data))
        return io.BytesIO(json.dumps({
            "choices": [{"message": {"content": '{"text":"ok"}'}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 42},
        }).encode())

    monkeypatch.setattr(llm, "urlopen", fake_api)
    backend = llm.OpenAICompatibleLLM(Config.from_env(mode="live"), tmp_path)
    backend.complete("write_section", "Write the section.", {"notes": "private"})
    review_payload = {"paper": "Draft", "papers": [], "results": {}}
    backend.complete("cold_review", "Review the manuscript.", review_payload)
    messages = requests[1]["messages"]
    assert [message["role"] for message in messages] == ["system", "user"]
    assert "cold_review" in messages[0]["content"]
    assert json.loads(messages[1]["content"]) == review_payload
    events = [json.loads(line) for line in (tmp_path / "llm_calls.jsonl").read_text().splitlines()]
    assert events[1]["usage"]["total_tokens"] == 42
    assert "test-token" not in str(events)
