import base64
import io
import json
import struct
import subprocess
import sys

import pytest

from sci_agent import literature, llm
from sci_agent.bfts import STAGES
from sci_agent.config import Config
from sci_agent.llm import OfflineMockLLM
from sci_agent.orchestrator import ResearchOrchestrator
from sci_agent.writeup import SECTIONS

from sci_tests.test_literature import entry, feed


TOPIC = "Adaptive Context Compression for Long-Horizon LLM Agents"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_run(root):
    tree = read(root / "bfts_tree.json")
    assert [stage["id"] for stage in tree["stages"]] == list(STAGES)
    assert list(tree["stage_winners"]) == list(STAGES)
    assert len(tree["nodes"]) >= 7
    by_id = {node["node_id"]: node for node in tree["nodes"]}
    assert all(winner in tree["best_path"] for winner in tree["stage_winners"].values())
    for stage, parent in zip(tree["stages"][1:], tree["stages"]):
        assert stage["seed"] == parent["stage_best_node"]
    assert tree["stages"][-1]["reason"] == "stop_stage"
    first, fixed = tree["nodes"][:2]
    assert (first["status"], fixed["action"], fixed["status"]) == ("buggy", "debug", "ok")
    assert fixed["parent_id"] == first["node_id"] and fixed["code_diff"]
    for stage in ("baseline_tuning", "creative_research"):
        nodes = [node for node in tree["nodes"] if node["stage"] == stage]
        drafts = [node for node in nodes if node["action"] == "draft"]
        assert len(drafts) >= 2 and len({node["parent_id"] for node in drafts}) == 1
        for node in nodes:
            if node["action"] == "improve":
                preceding = nodes[:nodes.index(node)]
                assert by_id[node["parent_id"]] == max(
                    (candidate for candidate in preceding if candidate["status"] == "ok"),
                    key=lambda candidate: candidate["primary_metric"]["value"],
                )
    result = read(root / "results.json")
    assert result == read(root / by_id[tree["champion"]]["result_path"])
    assert len(result["ablation_table"]) >= 3
    assert result["primary_metric"]["value"] == by_id[
        tree["stage_winners"]["creative_research"]]["primary_metric"]["value"]
    figures = sorted((root / "figures").glob("*.png"))
    assert [figure.name for figure in figures] == ["ablation.png", "comparison.png", "search_tree.png"]
    for figure in figures:
        data = figure.read_bytes()
        assert data.startswith(b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", data[16:24])
        assert width >= 1200 and height >= 700
    papers = read(root / "literature/papers.json")
    latex = (root / "paper.tex").read_text(encoding="utf-8")
    assert any(r"\cite{" + paper["cite_key"] + "}" in latex for paper in papers)
    assert r"\bibliography{references}" in latex and r"\includegraphics" in latex
    assert "search_tree.png" not in latex and r"\begin{table*}" not in latex
    assert r"\begin{table}[!htbp]" in latex and r"\FloatBarrier" in latex
    assert "$s_i=" in latex and (root / "references.bib").is_file()
    markdown = (root / "paper.md").read_text(encoding="utf-8")
    assert "search_tree.png" not in markdown
    assert all(f"## {section}" in markdown for section in SECTIONS)
    reviews = [read(root / "review" / f"review_v{version}.json") for version in (1, 2)]
    assert reviews[0]["scores"]["Overall"] < reviews[1]["scores"]["Overall"]
    initial = reviews[0]
    assert [review["perspective"] for review in initial["panel"]] == [
        "methodology", "novelty", "clarity",
    ]
    for dimension, score in initial["scores"].items():
        assert score == pytest.approx(sum(
            review["scores"][dimension] for review in initial["panel"]
        ) / 3)
    assert initial["meta"]["mean_overall"] == initial["overall"] == initial["scores"]["Overall"]
    assert initial["meta"]["decision"] == initial["decision"]
    assert initial["meta"]["weaknesses"] == initial["weaknesses"] == initial["Weaknesses"]
    assert len(initial["weaknesses"]) == 1
    assert initial["visual_review"]["status"] == "skipped"
    revision = read(root / "review/revision_diff.json")
    assert revision["diff"] and revision["before_sha256"] != revision["after_sha256"]
    assert revision["changed_sections"] == ["Discussion & Limitations"]


def test_offline_pipeline_and_review_isolation(tmp_path):
    reviews = []

    class Instrumented(OfflineMockLLM):
        def complete(self, stage, skill, payload):
            if stage.startswith("cold_review"):
                assert set(payload) == {"paper", "papers", "results", "figures"}
                assert "writer-only scratchpad" not in payload["paper"]
                reviews.append(payload["paper"])
            if stage == "write_section":
                payload["previous_sections"]["scratch"] = "writer-only scratchpad"
            return super().complete(stage, skill, payload)

    root = tmp_path / "offline"
    summary = ResearchOrchestrator(Config(topic=TOPIC), root, Instrumented()).run()
    assert summary["status"] == "complete" and summary["pdf_status"]["status"] == "disabled"
    assert (len(reviews) == 6 and reviews[:3] == [reviews[0]] * 3
            and reviews[3:] == [reviews[3]] * 3 and reviews[0] != reviews[3])
    verify_run(root)


def test_live_transport_drives_entire_pipeline(monkeypatch, tmp_path):
    requests = []
    arxiv_requests = []

    def provider(request, timeout):
        assert request.get_header("Authorization") == "Bearer test-token"
        body = json.loads(request.data)
        messages = body["messages"]
        assert [message["role"] for message in messages] == ["system", "user"]
        stage = messages[0]["content"].splitlines()[0].removeprefix("Current stage: ")
        payload = json.loads(messages[1]["content"])
        requests.append((stage, payload))
        answer = OfflineMockLLM._answer(stage, payload)
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": json.dumps(answer)},
                                                   "finish_reason": "stop"}],
                                      "usage": {"total_tokens": 42}}).encode())

    def arxiv(request, timeout):
        if "/pdf/" in request.full_url:
            return io.BytesIO(b"unavailable")
        arxiv_requests.append(request.full_url)
        return io.BytesIO(feed(entry("2401.00001v1", "Test evidence")))

    monkeypatch.setenv("SCI_AGENT_DISABLE_JIUWEN_LLM", "1")
    monkeypatch.setattr(llm, "urlopen", provider)
    monkeypatch.setattr(literature, "urlopen", arxiv)
    monkeypatch.setattr(literature, "sleep", lambda delay: None)
    monkeypatch.setattr(literature, "_next_request", 0.0)
    config = Config(topic=TOPIC, mode="live", api_key="test-token", model_name="test-model")
    root = tmp_path / "live"
    assert ResearchOrchestrator(config, root).run()["status"] == "complete"
    verify_run(root)
    assert len(arxiv_requests) == 4
    assert len(set(arxiv_requests)) == 4
    events = [json.loads(line) for line in (root / "llm_calls.jsonl").read_text().splitlines()]
    assert len(events) == len(requests)
    assert all(event["usage"]["total_tokens"] == 42 for event in events)
    traces = [json.loads(line) for line in (root / "rail_trace.jsonl").read_text().splitlines()]
    assert len(traces) == 2 * len(events)
    for event, before, after in zip(events, traces[::2], traces[1::2]):
        assert (before["phase"], after["phase"]) == ("before", "after")
        assert before["frozen_messages_sha256"] == after["frozen_messages_sha256"]
        assert after["frozen_messages_verified"] is True
        assert event["rail_guard"] == {key: value for key, value in after.items() if key != "phase"}
    assert "test-token" not in str(events)
    reviews = [payload for stage, payload in requests if stage.startswith("cold_review")]
    assert len(reviews) == 6
    assert sum(stage == "meta_review" for stage, _ in requests) == 2
    assert all(set(payload) == {"paper", "papers", "results", "figures"} for payload in reviews)


def test_cli_requires_a_topic(tmp_path):
    process = subprocess.run([sys.executable, "-m", "sci_agent", "run", "--mode", "offline",
                              "--output", str(tmp_path / "unused")],
                             capture_output=True, text=True, timeout=15)
    assert process.returncode == 2
    assert "required" in process.stderr and "--topic" in process.stderr


def test_vision_request_sends_pngs_as_image_content(monkeypatch, tmp_path):
    image = tmp_path / "comparison.png"
    png = b"\x89PNG\r\n\x1a\n"
    image.write_bytes(png)
    monkeypatch.setenv("VISION_MODEL_NAME", "test-vision")
    monkeypatch.setenv("VISION_API_BASE_URL", "https://vision.example/v1")
    monkeypatch.setenv("API_KEY", "test-token")
    monkeypatch.setenv("MODEL_NAME", "test-text")
    findings = [{"file": "comparison.png", "issue": "Label the vertical axis."}]

    def provider(request, timeout):
        body = json.loads(request.data)
        assert request.full_url == "https://vision.example/v1/chat/completions"
        assert body["model"] == "test-vision"
        content = body["messages"][1]["content"]
        assert content[1] == {"type": "text", "text": "comparison.png"}
        assert content[2]["type"] == "image_url"
        prefix, data = content[2]["image_url"]["url"].split(",", 1)
        assert prefix == "data:image/png;base64" and base64.b64decode(data) == png
        return io.BytesIO(json.dumps({
            "choices": [{"message": {"content": json.dumps({"findings": findings})}}],
        }).encode())

    monkeypatch.setenv("SCI_AGENT_DISABLE_JIUWEN_LLM", "1")
    monkeypatch.setattr(llm, "urlopen", provider)
    answer = llm.OpenAICompatibleLLM(Config.from_env(), tmp_path).review_figures([image])
    assert answer == {"status": "ok", "model": "test-vision", "findings": findings}


@pytest.mark.parametrize("code,expected", [
    ("print('hello')", "results.json"),
    ('''import json
json.dump({"main_table": [{"score": 1}], "failure_analysis": "None observed",
           "primary_metric": {"name": "other", "direction": "min", "value": 1}},
          open("results.json", "w"))
''', "benchmark changed"),
])
def test_sandbox_rejects_invalid_artifacts(tmp_path, code, expected):
    from sci_agent.sandbox import execute

    script = tmp_path / "bare.py"
    script.write_text(code, encoding="utf-8")
    execution = execute(script, tmp_path / "attempt", timeout=15, final_stage=False,
                        expected_metric={"name": "error", "direction": "min", "benchmark": "paired"})
    assert execution.returncode == 2
    assert expected in execution.stderr
