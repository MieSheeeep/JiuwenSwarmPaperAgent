"""四层自动化出版质检引擎（只读调用 skillpack 脚本，不修改第三方源码）。

L1 证据与统计一致性 / L2 摘要质量与 AI 味 / L3 审稿闭环合规 / L4 出版源码与 PDF。
结果聚合到 ``<output-dir>/verification/verification_report.json``，并由
``GENERATION_REPORT.md`` 渲染为表格。
"""
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILLS = ROOT / 'research/skillpacks/open-research-skills/skills'
MANUSCRIPT = SKILLS / 'prepare-conference-manuscripts/components'
ABSTRACT_SCRIPT = MANUSCRIPT / 'abstract/scripts/check_abstract.py'
REGISTER_SCRIPT = MANUSCRIPT / 'statistics-reporting/scripts/validate_analysis_register.py'
REVIEW_SCRIPT = MANUSCRIPT / 'manuscript-core/scripts/validate_review_report.py'
TEX_SCRIPT = MANUSCRIPT / 'manuscript-core/scripts/audit_tex.py'
PDF_SCRIPT = MANUSCRIPT / 'manuscript-core/scripts/audit_pdf.py'
PROFILE = Path(__file__).with_name('profiles') / 'iclr2026-pinned.json'
STAGE = 'anonymous_submission'
NUMBER = re.compile(r'\d+(?:\.\d+)?(?:[eE][-+]?\d+)?')

PROTOCOL_CONSTANTS = {
    0.0, 0.01, 0.02, 0.04, 0.05, 0.08, 0.1, 0.16, 0.2, 0.25, 0.4, 1.0, 2.0, 3.0, 4.0, 10.0,
    16, 24, 27, 32, 64, 128, 256, 512, 700, 960, 11520, 1200, 150, 180, 200, 1800, 2026, 2027,
    1e-12, 1e-10, 1e-6,
}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _relative_path(value):
    """把本机绝对路径转为仓库根相对路径，避免报告泄露用户名与中文路径。"""
    text = str(value)
    try:
        path = Path(text)
        if path.is_absolute():
            try:
                return path.resolve().relative_to(ROOT.resolve()).as_posix()
            except ValueError:
                return '<external>/' + path.name
    except (OSError, ValueError):
        pass
    return text.replace('\\', '/')


def _command_view(script, arguments):
    return ['python'] + [_relative_path(str(script))] + [_relative_path(item) for item in arguments]


def _run(script, arguments, timeout=180):
    command = [sys.executable, str(script), *arguments]
    started = time.monotonic()
    try:
        proc = subprocess.run(command, capture_output=True, text=True, encoding='utf-8',
                              timeout=timeout)
        payload = None
        if proc.stdout.strip():
            try:
                payload = json.loads(proc.stdout)
            except ValueError:
                payload = None
        return {'command': _command_view(script, arguments),
                'script': script.name, 'exit_code': proc.returncode,
                'duration_sec': round(time.monotonic() - started, 3),
                'stdout': proc.stdout[-4000:], 'stderr': proc.stderr[-2000:], 'payload': payload}
    except Exception as error:
        return {'command': [Path(command[0]).name] + [str(a) for a in arguments[1:]],
                'script': script.name, 'exit_code': None,
                'duration_sec': round(time.monotonic() - started, 3),
                'stdout': '', 'stderr': type(error).__name__ + ': ' + str(error), 'payload': None}


def _status(payload, exit_code):
    if isinstance(payload, dict):
        status = payload.get('status')
        if status in ('PASS', 'PASS_WITH_WARNINGS', 'FAIL'):
            return status
        errors = payload.get('errors')
        if isinstance(errors, int):
            return 'FAIL' if errors else ('PASS_WITH_WARNINGS' if payload.get('warnings') else 'PASS')
        findings = payload.get('findings')
        if isinstance(findings, list):
            if any(isinstance(item, dict) and item.get('priority') == 'P0' for item in findings):
                return 'FAIL'
            return 'PASS_WITH_WARNINGS' if findings else 'PASS'
    return 'PASS' if exit_code == 0 else 'FAIL'


def _values_from(obj):
    allowed = set()
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                allowed.add(float(value))
                for digits in (0, 1, 2, 3, 4):
                    allowed.add(round(float(value), digits))
            elif isinstance(value, str):
                numbers = [float(number) for number in NUMBER.findall(value)]
                allowed.update(numbers)
                for number in numbers:
                    for digits in (0, 1, 2, 3, 4):
                        allowed.add(round(number, digits))
            elif isinstance(value, (dict, list)):
                allowed |= _values_from(value)
    elif isinstance(obj, list):
        for item in obj:
            allowed |= _values_from(item)
    return allowed


def _abstract(markdown):
    match = re.search(r'^##\s*Abstract\s*\n+(.+?)(?=\n##\s|\Z)', markdown, re.S | re.I | re.M)
    return match.group(1).strip() if match else ''


def _layer_evidence(output):
    evidence = output / 'evidence'
    register = json.loads((evidence / 'analysis_register.json').read_text(encoding='utf-8'))
    claims = json.loads((evidence / 'claim_register.json').read_text(encoding='utf-8'))
    body = ''
    for name in ('paper.md', 'paper.tex'):
        path = output / name
        if not path.exists():
            continue
        text = path.read_text(encoding='utf-8')
        if name == 'paper.md':
            text = re.split(r'\n##\s*References\b', text)[0]
        else:
            text = re.sub(r'\\begin\{thebibliography\}.*?\\end\{thebibliography\}', '', text, flags=re.S)
        body += text
    allowed = set(PROTOCOL_CONSTANTS)
    sources_file = output / 'research' / 'sources.json'
    if sources_file.exists():
        allowed |= _values_from(json.loads(sources_file.read_text(encoding='utf-8')))
    allowed |= _values_from(register.get('analyses', []))
    allowed |= _values_from(register.get('metric_register', []))
    allowed |= _values_from(claims.get('claims', []))
    observed = {float(number) for number in NUMBER.findall(body)}
    orphan = sorted(observed - allowed)
    script = _run(REGISTER_SCRIPT, [str(evidence / 'analysis_register.json'),
                                    '--mode', 'final', '--format', 'json'])
    status = _status(script['payload'], script['exit_code'])
    if orphan:
        status = 'FAIL'
    return {'status': status,
            'diagnostics': {'orphan_numbers': [round(number, 6) for number in orphan[:20]],
                            'orphan_count': len(orphan),
                            'register_validation': script['payload'],
                            'exit_code': script['exit_code']},
            'runs': [script]}


def _layer_abstract(output):
    markdown = (output / 'paper.md').read_text(encoding='utf-8')
    abstract = _abstract(markdown)
    target = output / 'verification' / 'abstract.txt'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(abstract + '\n', encoding='utf-8')
    script = _run(ABSTRACT_SCRIPT, [str(target), '--json'])
    status = _status(script['payload'], script['exit_code'])
    diagnostics = dict(script['payload'] or {})
    diagnostics['exit_code'] = script['exit_code']
    diagnostics['extracted_words'] = len(abstract.split())
    return {'status': status, 'diagnostics': diagnostics, 'runs': [script]}


def _layer_review(output):
    review_path = output / 'review' / 'review_report.json'
    cold_path = output / 'review' / 'cold_review.json'
    script = _run(REVIEW_SCRIPT, [str(review_path), '--format', 'json'])
    status = _status(script['payload'], script['exit_code'])
    isolation_ok = False
    isolation = {}
    if cold_path.exists():
        cold = json.loads(cold_path.read_text(encoding='utf-8'))
        isolation = cold.get('isolation') or {}
        excluded = isolation.get('excluded') or []
        isolation_ok = isinstance(excluded, list) and 'writing_history' in excluded
    if not isolation_ok:
        status = 'FAIL'
    return {'status': status,
            'diagnostics': {'review_validation': script['payload'], 'isolation': isolation,
                            'isolation_recorded': isolation_ok, 'exit_code': script['exit_code']},
            'runs': [script]}


def _layer_publication(output):
    tex_script = _run(TEX_SCRIPT, [str(output / 'paper.tex'), '--profile', str(PROFILE),
                                   '--stage', STAGE, '--format', 'json'])
    status = _status(tex_script['payload'], tex_script['exit_code'])
    runs = [tex_script]
    diagnostics = {'tex_audit': tex_script['payload'], 'pdf_audit': None,
                   'pdf_present': (output / 'paper.pdf').is_file()}
    if diagnostics['pdf_present']:
        pdf_script = _run(PDF_SCRIPT, [str(output / 'paper.pdf'), '--profile', str(PROFILE),
                                       '--stage', STAGE, '--format', 'json'])
        runs.append(pdf_script)
        pdf_status = _status(pdf_script['payload'], pdf_script['exit_code'])
        diagnostics['pdf_audit'] = pdf_script['payload']
        if pdf_status == 'FAIL': status = 'FAIL'
        elif pdf_status == 'PASS_WITH_WARNINGS' and status == 'PASS': status = 'PASS_WITH_WARNINGS'
    return {'status': status, 'diagnostics': diagnostics, 'runs': runs}


def run_verification(output_dir):
    """依次执行四层质检并写入 verification_report.json。"""
    output = Path(output_dir)
    verification_dir = output / 'verification'
    verification_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    layers = {}
    for name, handler in (('L1_evidence_stats', _layer_evidence),
                          ('L2_abstract', _layer_abstract),
                          ('L3_review_compliance', _layer_review),
                          ('L4_publication_audit', _layer_publication)):
        try:
            layers[name] = handler(output)
        except Exception as error:
            layers[name] = {'status': 'FAIL',
                            'diagnostics': {'error': type(error).__name__ + ': ' + str(error)},
                            'runs': []}
    statuses = [layer['status'] for layer in layers.values()]
    if 'FAIL' in statuses:
        overall = 'FAIL'
    elif 'PASS_WITH_WARNINGS' in statuses:
        overall = 'PASS_WITH_WARNINGS'
    else:
        overall = 'PASS'
    report = {'overall_status': overall,
              'generated_at': _now(),
              'layers': layers,
              'summary_metrics': {
                  'layers_total': len(layers),
                  'layers_passed': statuses.count('PASS'),
                  'layers_warned': statuses.count('PASS_WITH_WARNINGS'),
                  'layers_failed': statuses.count('FAIL'),
                  'scripts_run': sum(len(layer['runs']) for layer in layers.values()),
                  'duration_sec': round(time.monotonic() - started, 3)}}
    (verification_dir / 'verification_report.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return report


def render_markdown(report):
    lines = ['## 六、四层自动化质检', '',
             f"- 总体状态：`{report['overall_status']}`",
             f"- 层数：{report['summary_metrics']['layers_total']}，"
             f"通过 {report['summary_metrics']['layers_passed']}，"
             f"警告 {report['summary_metrics']['layers_warned']}，"
             f"失败 {report['summary_metrics']['layers_failed']}", '',
             '| 层级 | 状态 | 脚本 | 关键诊断 |',
             '|---|---|---|---|']
    labels = {'L1_evidence_stats': 'L1 证据统计', 'L2_abstract': 'L2 摘要质量',
              'L3_review_compliance': 'L3 审稿合规', 'L4_publication_audit': 'L4 出版审计'}
    for name in ('L1_evidence_stats', 'L2_abstract', 'L3_review_compliance', 'L4_publication_audit'):
        layer = report['layers'][name]
        scripts = ', '.join(run['script'] for run in layer['runs']) or '—'
        diagnostic = layer['diagnostics']
        if name == 'L1_evidence_stats':
            key = f"orphan={diagnostic.get('orphan_count', 0)}"
        elif name == 'L2_abstract':
            key = f"words={diagnostic.get('word_count', diagnostic.get('extracted_words'))}, status={diagnostic.get('status')}"
        elif name == 'L3_review_compliance':
            key = f"isolation={diagnostic.get('isolation_recorded')}"
        else:
            key = f"pdf={diagnostic.get('pdf_present')}"
        lines.append(f"| {labels[name]} | `{layer['status']}` | {scripts} | {key} |")
    return '\n'.join(lines) + '\n'