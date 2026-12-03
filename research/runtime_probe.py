"""运行时能力探测：openjiuwen SDK、模型 API 配置、pdflatex。

只读探测，不写模型账本、不产生调用费用、不输出密钥。
"""
import importlib
import shutil
import subprocess

from research.llm_gateway import _http_probe, classify_error, resolve_config


def probe_openjiuwen():
    try:
        module = importlib.import_module('openjiuwen')
        return {'installed': True, 'version': getattr(module, '__version__', 'unknown'), 'error': None}
    except Exception as error:
        return {'installed': False, 'version': None,
                'error': type(error).__name__ + ': ' + str(error)}


def probe_pdflatex():
    path = shutil.which('pdflatex')
    if not path:
        return {'available': False, 'path': None, 'version': None}
    try:
        proc = subprocess.run([path, '--version'], capture_output=True, text=True, timeout=10)
        output = (proc.stdout or proc.stderr or '').strip().splitlines()
        version = output[0] if output else None
    except Exception:
        version = None
    return {'available': True, 'path': path, 'version': version}


def probe_api(*, model=None, base_url=None, do_probe=True):
    config = resolve_config(model=model, base_url=base_url)
    report = {'configured': bool(config['api_key']), 'key_source': config['api_key_source'],
              'base_url': config['api_base'], 'model': config['model']}
    if not report['configured']:
        report.update(status='unavailable', error_code='missing_api_key')
        return report
    if not do_probe:
        report.update(status='configured', error_code=None)
        return report
    try:
        result = _http_probe(config)
        report.update(status='ok', http_status=result.get('http_status'),
                      error_code=None, note=result.get('note'))
    except Exception as error:
        report.update(status='unavailable', error_code=classify_error(error).code)
    return report


def probe_runtime(*, model=None, base_url=None, do_api_probe=True):
    return {'python': {'version': __import__('sys').version.split()[0]},
            'openjiuwen': probe_openjiuwen(),
            'api': probe_api(model=model, base_url=base_url, do_probe=do_api_probe),
            'pdflatex': probe_pdflatex()}