"""OpenAI/DeepSeek 兼容模型网关：环境变量配置、预算护栏、错误分类与脱敏账本。

密钥只从运行期环境变量读取，从不写入配置、日志或账本。
"""
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import socket
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlparse

from research.artifacts import digest
from research.spend_reservation import UsdBudgetGuard

DEFAULT_BASE = 'https://api.deepseek.com'
DEFAULT_MODEL = 'deepseek-chat'
DEFAULT_PRICE_INPUT = 0.27
DEFAULT_PRICE_OUTPUT = 1.10
KEY_NAMES = ('API_KEY', 'DEEPSEEK_API_KEY', 'OPENAI_API_KEY')


class GatewayError(RuntimeError):
    code = 'gateway_error'

    def __init__(self, message, *, code=None, status=None):
        super().__init__(message)
        if code:
            self.code = code
        self.status = status


class MissingAPIKey(GatewayError):
    code = 'missing_api_key'


class AuthFailed(GatewayError):
    code = 'auth_failed'


class NetworkUnreachable(GatewayError):
    code = 'network_unreachable'


class BudgetExceeded(GatewayError):
    code = 'budget_exceeded'


class Timeout(GatewayError):
    code = 'timeout'


def resolve_api_key():
    for name in KEY_NAMES:
        value = os.environ.get(name)
        if value and value.strip():
            return value.strip(), name
    return None, None


def resolve_config(model=None, base_url=None):
    key, source = resolve_api_key()
    return {
        'api_key': key,
        'api_key_source': source,
        'api_base': (base_url or os.environ.get('API_BASE_URL') or DEFAULT_BASE).strip(),
        'model': (model or os.environ.get('MODEL_NAME') or DEFAULT_MODEL).strip(),
        'provider': 'openai-compatible',
        'price_input_per_mtok': float(os.environ.get('PRICE_INPUT_PER_MTOK', DEFAULT_PRICE_INPUT)),
        'price_output_per_mtok': float(os.environ.get('PRICE_OUTPUT_PER_MTOK', DEFAULT_PRICE_OUTPUT)),
    }


def classify_error(error):
    if isinstance(error, GatewayError):
        return error
    if isinstance(error, urllib.error.HTTPError):
        if error.code in (401, 403):
            return AuthFailed('Provider rejected credentials', status=error.code)
        if error.code == 429:
            return GatewayError('Provider rate limit', code='rate_limited', status=429)
        return GatewayError('Provider returned HTTP ' + str(error.code), code='provider_error', status=error.code)
    if isinstance(error, (socket.timeout, TimeoutError, asyncio.TimeoutError)):
        return Timeout('Model call timed out')
    if isinstance(error, urllib.error.URLError):
        if isinstance(error.reason, (socket.timeout, TimeoutError)):
            return Timeout('Model call timed out')
        return NetworkUnreachable('Network unreachable: ' + str(error.reason))
    if isinstance(error, OSError):
        return NetworkUnreachable('Network unreachable: ' + str(error))
    return GatewayError('Unexpected gateway failure: ' + type(error).__name__)


def _http_post(config, payload, timeout):
    request = urllib.request.Request(
        config['api_base'].rstrip('/') + '/chat/completions',
        data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json',
                 'Authorization': 'Bearer ' + config['api_key']},
        method='POST')
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def _http_probe(config, timeout=10):
    request = urllib.request.Request(
        config['api_base'].rstrip('/') + '/models',
        headers={'Authorization': 'Bearer ' + config['api_key']},
        method='GET')
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return {'status': 'ok', 'http_status': response.status}
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return {'status': 'ok', 'http_status': 404,
                    'note': 'models endpoint absent; chat completions may still work'}
        raise


class OpenAICompatibleGateway:
    """标准 Chat Completions 客户端；所有调用写入脱敏 JSONL 账本。"""

    def __init__(self, config, directory, *, max_budget_usd=0.50, timeout=120,
                 transport=None, probe_transport=None, simulate=None):
        self.config = config
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.ledger = self.directory / 'llm_calls.jsonl'
        self.max_budget_usd = float(max_budget_usd)
        if self.max_budget_usd <= 0:
            raise ValueError('Budget must be positive')
        self.timeout = timeout
        self.transport = transport or _http_post
        self.probe_transport = probe_transport or _http_probe
        self.simulate = simulate
        self.rows = self._read()
        self.guard = UsdBudgetGuard(self.max_budget_usd,
                                    spent_usd=sum(r.get('estimated_cost_usd', 0) for r in self.rows
                                                  if r.get('status') == 'ok'))

    def _read(self):
        if not self.ledger.exists():
            return []
        return [json.loads(line) for line in self.ledger.read_text(encoding='utf-8').split('\n') if line.strip()]

    def _append(self, row):
        row = {'call_id': uuid.uuid4().hex,
               'timestamp': datetime.now(timezone.utc).isoformat(),
               'model': self.config['model'],
               'endpoint_host': urlparse(self.config['api_base']).hostname,
               **row}
        with self.ledger.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        self.rows.append(row)
        return row

    def totals(self):
        return {'calls': len([r for r in self.rows if r.get('status') == 'ok']),
                'failed_calls': len([r for r in self.rows if r.get('status') == 'error']),
                'tokens': sum(r.get('usage', {}).get('total_tokens', 0)
                              for r in self.rows if r.get('status') == 'ok'),
                'spent_usd': round(self.guard.spent, 6),
                'budget_usd': self.max_budget_usd}

    def _estimate(self, messages, max_tokens):
        text = json.dumps(messages, ensure_ascii=False)
        input_tokens = max(1, len(text) // 4)
        cost = (input_tokens / 1_000_000 * self.config['price_input_per_mtok'] +
                max_tokens / 1_000_000 * self.config['price_output_per_mtok'])
        return input_tokens, max(cost, 0.000001)

    def probe(self):
        if self.simulate == 'api':
            raise NetworkUnreachable('Simulated API failure')
        if not self.config.get('api_key'):
            raise MissingAPIKey('No API key in ' + '/'.join(KEY_NAMES))
        try:
            return self.probe_transport(self.config)
        except Exception as error:
            raise classify_error(error) from error

    async def call(self, messages, tag, max_tokens=2000):
        if self.simulate == 'api':
            error = NetworkUnreachable('Simulated API failure')
            self._append({'tag': tag, 'status': 'error', 'error_code': error.code,
                          'messages_sha256': hashlib.sha256(
                              json.dumps(messages, ensure_ascii=False).encode('utf-8')).hexdigest()})
            raise error
        if not self.config.get('api_key'):
            raise MissingAPIKey('No API key in ' + '/'.join(KEY_NAMES))
        input_estimate, estimate_cost = self._estimate(messages, max_tokens)
        reserve = self.guard.reserve(estimate_cost)
        payload = {'model': self.config['model'], 'messages': messages,
                   'max_tokens': max_tokens, 'temperature': 0, 'stream': False}
        started = time.monotonic()
        try:
            data = await asyncio.to_thread(self.transport, self.config, payload, self.timeout)
        except Exception as error:
            classified = classify_error(error)
            self.guard.settle(reserve, 0.0)
            self._append({'tag': tag, 'status': 'error', 'error_code': classified.code,
                          'messages_sha256': hashlib.sha256(
                              json.dumps(messages, ensure_ascii=False).encode('utf-8')).hexdigest(),
                          'latency_sec': round(time.monotonic() - started, 3)})
            raise classified from error
        choices = data.get('choices') or []
        content = (choices[0].get('message') or {}).get('content') if choices else None
        usage = data.get('usage') or {}
        input_tokens = int(usage.get('prompt_tokens', input_estimate))
        output_tokens = int(usage.get('completion_tokens', 0))
        total_tokens = int(usage.get('total_tokens', input_tokens + output_tokens))
        actual_cost = (input_tokens / 1_000_000 * self.config['price_input_per_mtok'] +
                       output_tokens / 1_000_000 * self.config['price_output_per_mtok'])
        self.guard.settle(reserve, actual_cost)
        row = self._append({'tag': tag, 'status': 'ok' if isinstance(content, str) else 'error',
                            'error_code': None if isinstance(content, str) else 'empty_response',
                            'usage': {'input_tokens': input_tokens, 'output_tokens': output_tokens,
                                      'total_tokens': total_tokens},
                            'estimated_cost_usd': round(actual_cost, 8),
                            'latency_sec': round(time.monotonic() - started, 3),
                            'messages_sha256': hashlib.sha256(
                                json.dumps(messages, ensure_ascii=False).encode('utf-8')).hexdigest(),
                            'output_chars': len(content) if isinstance(content, str) else 0})
        if not isinstance(content, str):
            raise GatewayError('Provider returned no content', code='empty_response')
        return {'id': row['call_id'], 'output': content, 'model': self.config['model'],
                'usage': row['usage'], 'latency_sec': row['latency_sec'],
                'estimated_cost_usd': row['estimated_cost_usd']}


class ScriptedGateway:
    """测试与故障注入用：按顺序返回预设输出，不触网、不写密钥。"""

    def __init__(self, outputs, *, fail_at=None, error=None):
        self.outputs = list(outputs)
        self.calls = []
        self.fail_at = fail_at
        self.error = error or NetworkUnreachable('Scripted failure')

    async def call(self, messages, tag, max_tokens=2000):
        index = len(self.calls)
        self.calls.append({'messages': messages, 'tag': tag})
        if self.fail_at is not None and index == self.fail_at:
            raise self.error
        if index >= len(self.outputs):
            raise GatewayError('Scripted gateway exhausted', code='scripted_exhausted')
        output = self.outputs[index]
        if callable(output):
            try:
                text = output(messages, index)
            except TypeError:
                text = output(messages)
        else:
            text = output
        return {'id': 'scripted-' + str(index), 'output': text,
                'usage': {'input_tokens': 10, 'output_tokens': 10, 'total_tokens': 20},
                'model': 'scripted', 'latency_sec': 0.0, 'estimated_cost_usd': 0.0}

    def probe(self):
        if self.fail_at == 0:
            raise self.error
        return {'status': 'ok', 'http_status': 200}

    def totals(self):
        return {'calls': len(self.calls), 'failed_calls': 0,
                'tokens': 20 * len(self.calls), 'spent_usd': 0.0, 'budget_usd': 0.0}