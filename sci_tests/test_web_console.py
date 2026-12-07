import json
import threading
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import pytest

from sci_agent import web
from sci_agent.bfts import STAGES


@contextmanager
def console(runs_dir):
    with web.make_server(runs_dir, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            opener = build_opener(ProxyHandler({}))
            yield opener, f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def write(root, relative, data):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def test_console_displays_research_and_serves_figure(tmp_path):
    run = tmp_path / "example"
    write(run, "run_summary.json", {"status": "complete"})
    write(run, "literature/papers.json", [{"title": "Evidence", "cite_key": "example2024"}])
    write(run, "idea.json", {"title": "A research idea", "candidates": [{"title": "A"}]})
    write(run, "bfts_tree.json", {"champion": "n005",
          "stages": [{"id": stage} for stage in STAGES], "nodes": [
        {"node_id": "n005", "stage": "ablation_and_plotting", "parent_id": "n004",
         "status": "ok", "code_path": "scripts/exp_n005.py", "code_diff": "+x = 1"},
    ]})
    write(run, "scripts/exp_n005.py", "x = 1\n")
    write(run, "figures/arbitrary_plot.png", b"test image")
    write(run, "paper.md", "# Example")
    write(run, "review/review_v1.json", {"scores": {"Overall": 4}})
    write(run, "review/review_v2.json", {"scores": {"Overall": 5}})
    write(run, "review/revision_diff.json", {"diff": "+ New paragraph"})

    with console(tmp_path) as (opener, base):
        with opener.open(base + "/", timeout=5) as response:
            page = response.read().decode("utf-8")
            assert "Research Console" in page
            for panel in ("ideation", "experiments", "paper", "review-panel"):
                assert f'aria-controls="{panel}"' in page
        with opener.open(base + "/api/runs", timeout=5) as response:
            assert json.load(response)[0]["id"] == "example"
        with opener.open(base + "/api/runs/example", timeout=5) as response:
            data = json.load(response)
            assert data["papers"][0]["cite_key"] == "example2024"
            assert data["idea"]["title"] == "A research idea"
            assert [stage["id"] for stage in data["tree"]["stages"]] == list(STAGES)
            assert all(stage in page for stage in STAGES)
            assert data["tree"]["nodes"][0]["code_diff"] == "+x = 1"
            assert data["scripts"]["scripts/exp_n005.py"] == "x = 1\n"
            assert data["paper"] == "# Example"
            assert data["review_v1"]["scores"]["Overall"] == 4
            assert data["review_v2"]["scores"]["Overall"] == 5
            assert data["revision"]["diff"] == "+ New paragraph"
            assert data["figures"] == ["arbitrary_plot.png"]
        with opener.open(base + "/api/runs/example/figures/arbitrary_plot.png", timeout=5) as response:
            assert response.headers.get_content_type() == "image/png"
            assert response.read() == b"test image"
        with opener.open(base + "/api/runs/example/download/paper.md", timeout=5) as response:
            assert response.read() == b"# Example"
        for route in ("/api/runs/%2e%2e", "/api/runs/example/figures/%2E%2E%2Fpaper.md"):
            with pytest.raises(HTTPError) as exc:
                opener.open(base + route, timeout=5)
            assert exc.value.code == 404


def test_console_launches_arbitrary_topic(tmp_path, monkeypatch):
    received = []
    started = threading.Event()

    def launch(output, mode, topic, live_arxiv):
        received.append((output, mode, topic, live_arxiv))
        started.set()

    monkeypatch.setattr(web, "launch", launch)
    with console(tmp_path) as (opener, base):
        endpoint = base + "/api/runs"
        data = {"mode": "offline", "topic": "多智能体协作与稀疏通信", "live_arxiv": True}
        body = json.dumps(data).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        with opener.open(Request(endpoint, body, headers), timeout=5) as response:
            assert response.status == 202
            run_id = json.load(response)["id"]
        assert started.wait(5)
        assert received == [(tmp_path / run_id, "offline", data["topic"], True)]
        with opener.open(base + "/api/runs/" + run_id, timeout=5) as response:
            assert json.load(response)["summary"]["status"] == "starting"
        bad_body = json.dumps({**data, "topic": " "}).encode("utf-8")
        with pytest.raises(HTTPError) as exc:
            opener.open(Request(endpoint, bad_body, headers), timeout=5)
        assert exc.value.code == 400
        with pytest.raises(HTTPError) as exc:
            opener.open(Request(endpoint, body, {**headers, "Origin": "https://other.example"}), timeout=5)
        assert exc.value.code == 403
