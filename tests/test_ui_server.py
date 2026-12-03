"""本地 Web 控制台的最小回归：首页、doctor 与 runs 接口。"""
import json
import threading
from urllib.request import urlopen

import pytest

from research.ui_server import create_server

pytestmark = pytest.mark.offline_core


@pytest.fixture()
def base_url():
    server = create_server(port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield 'http://127.0.0.1:' + str(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()


def _get(base, path):
    with urlopen(base + path, timeout=15) as response:
        return response.status, response.read().decode('utf-8')


def test_index_returns_html(base_url):
    status, body = _get(base_url, '/')
    assert status == 200
    assert 'Paper Agent Console' in body
    assert '/api/doctor' in body
    assert '生成科研论文' in body


def test_doctor_api_returns_json(base_url):
    status, body = _get(base_url, '/api/doctor')
    assert status == 200
    data = json.loads(body)
    assert set(('python', 'openjiuwen', 'api', 'pdflatex')) <= set(data)
    assert isinstance(data['api'].get('configured'), bool)
    assert isinstance(data['openjiuwen'].get('installed'), bool)
    assert isinstance(data['pdflatex'].get('available'), bool)


def test_runs_api_returns_json_list(base_url):
    status, body = _get(base_url, '/api/runs')
    assert status == 200
    data = json.loads(body)
    assert isinstance(data, dict)
    assert isinstance(data.get('runs'), list)