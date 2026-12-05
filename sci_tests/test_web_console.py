import json
import threading
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

import pytest

from sci_agent.web import make_server


def test_console_http(tmp_path):
    run = tmp_path / "example"
    run.mkdir()
    (run / "run_summary.json").write_text('{"status":"complete"}')
    (run / "paper.md").write_text("# Example")
    with make_server(tmp_path, port=0) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            opener = build_opener(ProxyHandler({}))
            with opener.open(base + "/") as response:
                assert response.status == 200 and b"SolutionTree" in response.read()
            with opener.open(base + "/api/runs") as response:
                assert json.load(response)[0]["id"] == "example"
            with opener.open(base + "/api/runs/example") as response:
                assert json.load(response)["paper"] == "# Example"
            with pytest.raises(HTTPError) as exc:
                opener.open(base + "/api/runs/%2e%2e")
            assert exc.value.code == 404
        finally:
            server.shutdown()
            thread.join()
