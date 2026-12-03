"""M2 网关、双模写作、隔离冷审、修订与故障回退的离线回归。"""
import asyncio
import copy
import json
from pathlib import Path

import pytest

from research.llm_gateway import (BudgetExceeded, GatewayError, OpenAICompatibleGateway,
                                  ScriptedGateway, resolve_config)
from research.paper_agent import generate, main

pytestmark = pytest.mark.offline_core

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'sample_literature_pack.json'


def _writer(messages, index):
    data = json.loads(messages[-1]['content'])
    draft = data['draft']
    return json.dumps({'title': draft['title'], 'sections': draft['sections']})


def _reviewer(messages, index):
    if index == 1:
        return json.dumps({
            'dimensions': {'soundness': 7, 'evidence_binding': 8, 'scope_honesty': 8,
                           'writing': 7, 'reproducibility': 7},
            'weaknesses': [{'location': 'Limitations', 'issue': 'Novelty boundary is implicit',
                            'severity': 'minor'}],
            'overclaims': [],
            'actions': [{'location': 'Limitations',
                         'instruction': 'State explicitly that novelty remains unverified.'}],
            'decision': 'revise'})
    return json.dumps({
        'dimensions': {'soundness': 8, 'evidence_binding': 9, 'scope_honesty': 9,
                       'writing': 8, 'reproducibility': 8},
        'weaknesses': [], 'overclaims': [], 'actions': [], 'decision': 'accept'})


def _reviser(messages, index):
    data = json.loads(messages[-1]['content'])
    manuscript = data['manuscript']
    sections = copy.deepcopy(manuscript['sections'])
    for section in sections:
        if section['heading'] == 'Limitations':
            section['text'] += (' The novelty boundary is stated explicitly: novelty remains '
                                'unverified in this offline audit.')
    return json.dumps({'title': manuscript['title'], 'sections': sections,
                       'changes': [{'location': 'Limitations', 'before': 'implicit boundary',
                                    'after': 'explicit novelty boundary'}]})


def _fake_transport(config, payload, timeout):
    return {'choices': [{'message': {'content': '{"ok": true}'}}],
            'usage': {'prompt_tokens': 2, 'completion_tokens': 3, 'total_tokens': 5}}


def _fake_probe(config, timeout=10):
    return {'status': 'ok', 'http_status': 200}


def test_mock_live_pipeline_with_cold_review_and_revision(tmp_path):
    gateway = ScriptedGateway([_writer, _reviewer, _reviser, _reviewer])
    output = tmp_path / 'run'
    result = asyncio.run(generate(study='pilot_pruning', literature_file=str(FIXTURE),
                                  output_dir=str(output), enable_model=True, gateway=gateway))
    assert result['status'] == 'completed'
    assert result['writer_mode'] == 'live_llm'
    trace = json.loads((output / 'generation_trace.json').read_text(encoding='utf-8'))
    assert trace['writer_mode'] == 'live_llm'
    assert trace['model_calls'] == 4
    assert trace['fallback_reasons'] == []
    cold = json.loads((output / 'review/cold_review.json').read_text(encoding='utf-8'))
    assert cold['decision'] == 'accept'
    assert cold['round'] == 2
    assert cold['review_mode'] == 'live_llm'
    diff = json.loads((output / 'review/revision_diff.json').read_text(encoding='utf-8'))
    assert diff['rounds'] == 1
    assert diff['manuscript_changed'] is True
    assert diff['score_delta']['soundness'] == 1
    paper = (output / 'paper.md').read_text(encoding='utf-8')
    assert 'novelty remains unverified in this offline audit' in paper


def test_budget_guard_blocks_over_budget(tmp_path):
    config = {'api_key': 'sk-test-not-real', 'api_base': 'https://api.deepseek.com',
              'model': 'deepseek-chat', 'provider': 'openai-compatible',
              'price_input_per_mtok': 0.27, 'price_output_per_mtok': 1.10,
              'api_key_source': 'API_KEY'}
    gateway = OpenAICompatibleGateway(config, tmp_path, max_budget_usd=1e-9,
                                      transport=_fake_transport, probe_transport=_fake_probe)
    with pytest.raises(GatewayError) as excinfo:
        asyncio.run(gateway.call([{'role': 'user', 'content': 'hello'}], 'budget/test', 1000))
    assert excinfo.value.code == 'budget_exceeded'


def test_no_key_falls_back_to_deterministic(tmp_path, monkeypatch):
    for name in ('API_KEY', 'DEEPSEEK_API_KEY', 'OPENAI_API_KEY'):
        monkeypatch.delenv(name, raising=False)
    output = tmp_path / 'fallback'
    result = asyncio.run(generate(study='pilot_pruning', literature_file=str(FIXTURE),
                                  output_dir=str(output), enable_model=True, until='question'))
    assert result['writer_mode'] == 'fallback_deterministic_offline'
    assert any(reason['code'] == 'missing_api_key' for reason in result['fallback_reasons'])


def test_strict_live_exit_is_nonzero(tmp_path, capsys):
    output = tmp_path / 'strict'
    code = main(['--study', 'pilot_pruning', '--literature-file', str(FIXTURE),
                 '--output-dir', str(output), '--enable-model',
                 '--simulate-failure', 'api', '--strict-live'])
    captured = json.loads(capsys.readouterr().out)
    assert code == 2
    assert captured['status'] == 'strict_live_failed'
    assert captured['error_code'] == 'network_unreachable'


def test_api_key_never_leaks_to_ledger(tmp_path, monkeypatch):
    secret = 'sk-test-secret-123'
    monkeypatch.setenv('API_KEY', secret)
    config = resolve_config()
    assert config['api_key_source'] == 'API_KEY'
    gateway = OpenAICompatibleGateway(config, tmp_path, max_budget_usd=1.0,
                                      transport=_fake_transport, probe_transport=_fake_probe)
    asyncio.run(gateway.call([{'role': 'user', 'content': 'hello'}], 'leak/test', 32))
    ledger = (tmp_path / 'llm_calls.jsonl').read_text(encoding='utf-8')
    assert secret not in ledger
    assert 'Bearer' not in ledger
    assert gateway.totals()['calls'] == 1