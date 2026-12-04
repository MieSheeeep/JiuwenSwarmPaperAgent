"""Regression tests verifying CCF BDCI x openJiuwen competition readiness fixes."""
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.offline_core
def test_latex_utils_escape_citations_json_and_pdflatex():
    from research.workflow import latex_utils

    # Cross-platform pdflatex flags: never pass -disable-installer on TeX Live.
    latex_utils.is_miktex.cache_clear()
    with patch.object(latex_utils, 'is_miktex', return_value=False):
        cmd = latex_utils.pdflatex_command('pdflatex', 'paper.tex')
        assert '-disable-installer' not in cmd
        assert '-no-shell-escape' in cmd
        assert cmd[-1] == 'paper.tex'
    with patch.object(latex_utils, 'is_miktex', return_value=True):
        cmd_mk = latex_utils.pdflatex_command('pdflatex', 'paper.tex')
        assert '-disable-installer' in cmd_mk

    # Inline math preservation, currency escaping, and Unicode symbol mapping.
    text = 'Cost is $100 (range $10-$20) with threshold $\\alpha = 0.05$ and Δ ≥ 0.1 — “verified”.'
    escaped = latex_utils.tex_escape(text, preserve_math=True)
    assert r'\$100' in escaped
    assert r'\$10-\$20' in escaped
    assert r'$\alpha = 0.05$' in escaped
    assert r'$\Delta$' in escaped
    assert r'$\ge$' in escaped
    assert '--' in escaped
    assert "``verified''" in escaped

    # Citation rendering for exact IDs, versionless IDs, and escaped \citep{...}.
    refs = [{'id': '2504.19413v2', 'title': 'Mem0'}]
    raw = latex_utils.tex_escape('As shown in [2504.19413] and \\citep{2504.19413v2}.')
    linked = latex_utils.render_citations(raw, refs)
    assert linked.count(r'\citep{ref0}') == 2

    # Resilient JSON extraction from markdown fences and prose wrappers.
    assert latex_utils.extract_json_object('```json\n{"ok": true, "n": 3}\n```') == {'ok': True, 'n': 3}
    assert latex_utils.extract_json_object('Here is the result:\n{"action": "final", "payload": {"x": 1}}\nDone.') == {
        'action': 'final',
        'payload': {'x': 1},
    }


@pytest.mark.offline_core
def test_rails_patch_exports_and_no_global_logging_disable():
    targets = [
        REPO_ROOT / 'upstream_jiuwen_rails/common/rails/frozen_messages_rail.py',
        REPO_ROOT / 'research/agent_invocation.py',
        REPO_ROOT / 'baseline/runtime.py',
        REPO_ROOT / 'output/framework_contribution.patch',
    ]
    for path in targets:
        content = path.read_text(encoding='utf-8')
        assert 'logging.disable(logging.CRITICAL)' not in content, f'Global logging suppression found in {path}'

    init_text = (REPO_ROOT / 'upstream_jiuwen_rails/common/rails/__init__.py').read_text(encoding='utf-8')
    assert 'FrozenMessagesRail' in init_text

    patch_text = (REPO_ROOT / 'output/framework_contribution.patch').read_text(encoding='utf-8')
    assert 'from jiuwenswarm.agents.harness.common.rails.frozen_messages_rail import FrozenMessagesRail' in patch_text
    assert '"FrozenMessagesRail"' in patch_text

    # Unrelated phone tool bloat and 38MB vendored ppt-master should be removed.
    assert not (REPO_ROOT / 'upstream_jiuwen_rails/common/tools/xiaoyi_phone_tools').exists()
    assert not (REPO_ROOT / 'extras/ppt_tooling/ppt-master').exists()


@pytest.mark.offline_core
def test_model_gateway_active_wall_clock_allows_pause_resume(tmp_path):
    from research.model_gateway import BudgetExceeded, ModelGateway, append_durable

    config = {'provider': 'openai', 'model': 'gpt-4o-mini', 'api_base': 'https://example.invalid/v1', 'api_key': 'x'}
    ledger = tmp_path / 'ledger'
    ledger.mkdir()
    old_ts = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    append_durable(ledger / 'requests.jsonl', {
        'id': 'req1', 'fingerprint': 'fp1', 'tag': 't1', 'messages_hash': 'h1',
        'reserved_tokens': 100, 'max_output_tokens': 32, 'created_at': old_ts,
    })
    append_durable(ledger / 'calls.jsonl', {
        'id': 'req1', 'fingerprint': 'fp1', 'tag': 't1', 'model': 'gpt-4o-mini',
        'output': 'ok', 'messages': [], 'usage': {'input_tokens': 10, 'output_tokens': 5, 'total_tokens': 15},
        'status': 'ok', 'elapsed_seconds': 2.0,
    })

    async def fake_invoke(on_response):
        on_response('done', {'input_tokens': 10, 'output_tokens': 5, 'total_tokens': 15}, [])
        return 'done'

    # Default strict mode blocks after wall_seconds since first request.
    strict_gw = ModelGateway(config, ledger, max_total_tokens=10000, max_calls=10, wall_seconds=60,
                             count_tokens=lambda s: len(s) // 4)
    with pytest.raises(BudgetExceeded):
        asyncio.run(strict_gw.call([{'role': 'user', 'content': 'hi'}], 't2', max_tokens=32, invoke=fake_invoke))

    # Active mode sums active call seconds + session elapsed, allowing multi-hour pause/resume.
    active_gw = ModelGateway(config, ledger, max_total_tokens=10000, max_calls=10, wall_seconds=60,
                             count_tokens=lambda s: len(s) // 4, wall_clock_mode='active')
    row = asyncio.run(active_gw.call([{'role': 'user', 'content': 'hi'}], 't2', max_tokens=32, invoke=fake_invoke))
    assert row['output'] == 'done'


@pytest.mark.offline_core
def test_agent_executor_fenced_json_and_cached_usage_no_double_count(tmp_path):
    from research.workflow.agents import AgentExecutor
    from research.workflow.engine import Context, Workflow

    Workflow.create(tmp_path, 'Cached usage test')

    async def cached_model(messages, context, step):
        return {
            'id': 'cached-1',
            'output': '```json\n{"action": "final", "payload": {"sources": [{"id": "s1", "title": "T", "url": "https://example.org", "reading_scope": "abstract"}], "comparison": "ok", "limitations": []}}\n```',
            'usage': {'input_tokens': 400, 'output_tokens': 100, 'total_tokens': 500},
            'accounted_usage': {'calls': 0, 'tokens': 0},
        }

    executor = AgentExecutor(cached_model, tools=())
    ctx = Context(
        stage='literature',
        inputs={},
        feedback=[],
        directory=tmp_path,
        remaining={'calls': 5, 'tokens': 100},
        tools=None,
    )
    res = asyncio.run(executor(ctx))
    assert res.usage == {'calls': 0, 'tokens': 0}
    assert res.payload['sources'][0]['id'] == 's1'


@pytest.mark.offline_core
def test_orchestrator_returns_failed_on_non_pruned_failure(tmp_path):
    from research.workflow.registry import Registry
    from research.workflow.tournament import AutonomousResearchOrchestrator, TopicCandidate

    cand = TopicCandidate(
        id='cand_1',
        title='Agent Memory Budget Study',
        hypothesis='Bitemporal indexing improves accuracy under revisions.',
        theoretical_delta='Bitemporal invalidation plus context budget enforcement.',
        prior_work_comparison=[{'paper': 'Mem0', 'gap': 'No bitemporal budget proof'}],
        baseline_risk='Low',
        feasibility_score=4.5,
        novelty_score=4.5,
        significance_score=4.5,
        falsification_condition='Accuracy drop < 5%',
    )

    def make_failing_registry(project_dir, candidate):
        reg = Registry()

        async def fail_lit(ctx):
            raise RuntimeError('Simulated API failure')

        reg.stage('literature', fail_lit)
        return reg

    orch = AutonomousResearchOrchestrator(tmp_path, [cand], make_failing_registry, max_fallbacks=0)
    result = asyncio.run(orch.run(until='literature'))
    assert result['status'] == 'failed'
    assert result['workflow_status']['status'] == 'needs_input'


@pytest.mark.offline_core
def test_conference_review_dedup_and_material_projection():
    from research.workflow.conference_review import (
        ConferenceReviewPanel,
        ReviewerReport,
        _project_review_material,
    )

    reports = [
        ReviewerReport('r1', 'theorist', 7.0, 7.0, 7.0, 7.0, 7.2, 4, 's', ['ok'],
                       ['Missing latency ablation', 'Small sample'], [], ['Check seeds']),
        ReviewerReport('r2', 'empiricist', 7.0, 7.0, 7.0, 7.0, 7.2, 4, 's', ['ok'],
                       ['missing latency ablation', 'Needs stronger baseline'], [], ['check seeds']),
    ]
    decision = ConferenceReviewPanel.adjudicate(reports)
    latency_issues = [i for i in decision.issues if 'latency ablation' in i.lower()]
    seed_flags = [i for i in decision.issues if 'check seeds' in i.lower()]
    assert len(latency_issues) == 1
    assert len(seed_flags) == 1

    material = {
        'manuscript': {'title': 'Paper', 'sections': [], 'references': [], 'internal_secret': 'drop'},
        'dataset': [{'id': 't1', 'gold_answer': 'LEAKED_LABEL'}],
        'design': {'k': 1},
        'metrics': {'acc': 0.9},
        'results': [{'task_id': f't{i}', 'method': 'm', 'em': 1, 'raw_prompt': 'HUGE'} for i in range(50)],
    }
    projected = _project_review_material(material)
    assert 'dataset' not in projected
    assert 'internal_secret' not in projected['manuscript']
    assert projected['results_summary']['total_rows'] == 50
    assert len(projected['results_summary']['sample_rows']) == 6
    assert 'raw_prompt' not in projected['results_summary']['sample_rows'][0]


@pytest.mark.offline_core
def test_workflow_pilot_pivot_target_validation(tmp_path):
    from research.workflow.engine import StageResult, Workflow

    w = Workflow.create(tmp_path, 'Pivot validation')
    w.accept('literature', StageResult({
        'sources': [{'id': 's1', 'title': 'T', 'url': 'https://example.org', 'reading_scope': 'abstract'}],
        'comparison': 'c', 'limitations': [],
    }))
    w.accept('question', StageResult({
        'question': 'q', 'hypothesis': 'h', 'source_ids': ['s1'], 'falsification': 'f',
    }))
    w.accept('design', StageResult({
        'dataset': 'synthetic', 'split': {'dev': 1}, 'methods': ['b', 'a'],
        'metrics': ['m'], 'acceptance': {'ok': True}, 'budget': {},
    }))
    w.accept('implementation', StageResult({'adapter': 'local', 'version': '1.0', 'capabilities': ['run']}))

    # Invalid pivot_target (e.g., 'export') must be rejected.
    with pytest.raises(ValueError, match='Pilot pivot target'):
        w.accept('pilot', StageResult({
            'passed': False, 'decision': 'pivot', 'pivot_target': 'export', 'metrics': {}, 'diagnostics': [],
        }))

    # Valid pivot_target ('design') rolls back design/implementation/pilot cleanly.
    w.accept('pilot', StageResult({
        'passed': False, 'decision': 'pivot', 'pivot_target': 'design', 'metrics': {}, 'diagnostics': [],
    }))
    assert w.next_stage() == 'design'


@pytest.mark.offline_core
def test_flash_backend_and_skillpack_compact_and_native_skill(tmp_path):
    from research.workflow.digits_profile import FlashBackend
    from research.workflow.skillpack import SkillPack

    fb = FlashBackend()
    assert fb.allowed_models is None
    fb_restricted = FlashBackend(allowed_models=('deepseek-flash',))
    assert fb_restricted.allowed_models == ('deepseek-flash',)

    pack = SkillPack()
    assert pack.verify()['integrity'] == 'verified'
    compact_text = pack.instructions('writing/draft', tmp_path, compact=True)
    full_text = pack.instructions('writing/draft', tmp_path, compact=False)
    assert len(compact_text) < len(full_text)
    assert 'Prepare Conference Manuscripts' in compact_text
    assert 'Return JSON' in compact_text

    skill_md = REPO_ROOT / 'skills/jiuwenswarm-paper-agent/SKILL.md'
    team_yaml = REPO_ROOT / 'skills/jiuwenswarm-paper-agent/config/team_config.yaml'
    assert skill_md.is_file()
    assert team_yaml.is_file()
    cfg = yaml.safe_load(team_yaml.read_text(encoding='utf-8'))
    team_cfg = cfg['modes']['team']
    assert team_cfg['team_name'] == 'jiuwenswarm-paper-agent'
    assert len(team_cfg['teammates']) >= 4
    assert len(team_cfg['rails']) == 3


@pytest.mark.offline_core
def test_competition_docs_and_token_redaction():
    # Ensure leaked token is gone across docs and PPT scripts, and score scale is corrected.
    for rel in (
        'docs/external_reviews/pilot_pruning_review_4.9.md',
        'extras/ppt_tooling/scripts/build_group6_master_presentation.py',
        'extras/ppt_tooling/scripts/build_unified_master_presentation.py',
    ):
        text = (REPO_ROOT / rel).read_text(encoding='utf-8')
        assert 'f6ZtvxO58' not in text, f'Leaked token remains in {rel}'

    ext_rev = (REPO_ROOT / 'docs/external_reviews/pilot_pruning_review_4.9.md').read_text(encoding='utf-8')
    assert '\x0c' not in ext_rev

    readme = (REPO_ROOT / 'README.md').read_text(encoding='utf-8')
    assert '4.9/5.0' not in readme
    assert '4.9 / 10' in readme or '4.9/10' in readme

    for rel in (
        'docs/architecture.md',
        'docs/module_call.md',
        'docs/innovation.md',
        'framework_contribution.md',
        'resource_report.md',
        '提交说明.md',
    ):
        p = REPO_ROOT / rel
        assert p.is_file() and p.stat().st_size > 200, f'Deliverable missing or empty: {rel}'


@pytest.mark.offline_core
def test_delivery_bundle_includes_official_docs_skill_and_all_rails(tmp_path):
    from research.artifacts import file_digest
    from research.workflow.delivery import build_release
    from research.workflow.engine import StageResult, Workflow

    w = Workflow.create(tmp_path, 'Bundle verification')
    w.accept('literature', StageResult({
        'sources': [{'id': '2504.19413', 'title': 'Mem0', 'url': 'https://arxiv.org/abs/2504.19413', 'reading_scope': 'abstract'}],
        'comparison': 'c', 'limitations': [],
    }))
    w.accept('question', StageResult({
        'question': 'q', 'hypothesis': 'h', 'source_ids': ['2504.19413'], 'falsification': 'f',
    }))
    w.accept('design', StageResult({
        'dataset': 'synthetic', 'split': {'dev': 1}, 'methods': ['b', 'a'],
        'metrics': ['m'], 'acceptance': {'ok': True}, 'budget': {},
    }))
    w.accept('implementation', StageResult({'adapter': 'local', 'version': '1.0', 'capabilities': ['run']}))
    w.accept('pilot', StageResult({'passed': True, 'metrics': {'acc': 0.9}, 'diagnostics': []}))
    w.accept('experiment', StageResult({
        'protocol_hash': w.state['stages']['design']['sha256'], 'results': [{'x': 1}], 'resources': {'calls': 0},
    }))
    w.accept('analysis', StageResult({'metrics': {'acc': 0.9}, 'claims': [], 'limitations': []}))
    w.accept('writing', StageResult({
        'evidence_hash': w.state['stages']['analysis']['sha256'], 'title': 'T',
        'sections': [{'heading': 'Abstract', 'body': 'B'}], 'references': [],
    }))
    w.accept('review', StageResult({'decision': 'accept', 'issues': [], 'audit': {'ok': True}}))

    paper_dir = tmp_path / 'workspace/paper'
    paper_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = paper_dir / 'paper.pdf'
    pdf_path.write_bytes(b'%PDF-1.4\n% minimal test pdf\n')
    compiled = {'files': {'workspace/paper/paper.pdf': file_digest(pdf_path)}}

    bundle = build_release(tmp_path, compiled, team='TestTeam')
    archive = tmp_path / bundle['archive']
    assert archive.is_file()
    with ZipFile(archive, 'r') as zf:
        names = set(zf.namelist())
        for required in (
            'TestTeam/paper/paper.pdf',
            'TestTeam/docs/architecture.md',
            'TestTeam/docs/module_call.md',
            'TestTeam/docs/innovation.md',
            'TestTeam/framework_contribution.md',
            'TestTeam/resource_report.md',
            'TestTeam/提交说明.md',
            'TestTeam/framework_contribution.patch',
            'TestTeam/code/skills/jiuwenswarm-paper-agent/SKILL.md',
            'TestTeam/code/upstream_jiuwen_rails/common/context_budget.py',
            'TestTeam/code/upstream_jiuwen_rails/common/versioned_memory.py',
            'TestTeam/code/upstream_jiuwen_rails/common/rails/__init__.py',
            'TestTeam/code/upstream_jiuwen_rails/common/rails/context_budget_rail.py',
            'TestTeam/code/upstream_jiuwen_rails/common/rails/frozen_messages_rail.py',
            'TestTeam/code/upstream_jiuwen_rails/common/rails/versioned_memory_rail.py',
        ):
            assert required in names, f'Missing from release bundle: {required}'
        rr = zf.read('TestTeam/resource_report.md').decode('utf-8')
        assert 'Stage Execution Summary' in rr


@pytest.mark.e2e_offline
def test_agent_memory_e2e_pipeline_passes_all_four_verification_layers(tmp_path):
    import json
    from research.paper_agent import generate

    lit_file = REPO_ROOT / 'tests/fixtures/agent_memory_literature_pack.json'
    out_dir = tmp_path / 'agent_memory_run'
    result = asyncio.run(generate(
        study='agent_memory',
        output_dir=out_dir,
        literature_file=lit_file,
        compile_pdf=False,
    ))
    assert result['status'] == 'completed'
    assert result['routing_status'] == 'executable'
    verification = json.loads((out_dir / 'verification/verification_report.json').read_text(encoding='utf-8'))
    assert verification['overall_status'] == 'PASS'
    assert verification['summary_metrics']['layers_passed'] == 4
    assert verification['layers']['L1_evidence_stats']['diagnostics']['orphan_count'] == 0
    assert verification['layers']['L2_abstract']['status'] == 'PASS'
    assert verification['layers']['L3_review_compliance']['status'] == 'PASS'
    assert verification['layers']['L4_publication_audit']['status'] == 'PASS'
    assert (out_dir / 'paper.tex').is_file()
    assert (out_dir / 'figures/figure-1.png').is_file()
    assert (out_dir / 'figures/figure-2.png').is_file()
    report = (out_dir / 'GENERATION_REPORT.md').read_text(encoding='utf-8')
    assert 'agent_memory_literature_pack.json' in report
    assert str(lit_file) not in report  # Should not leak full host filesystem path.
    assert 'export=`tex_only`' in report


@pytest.mark.offline_core
def test_openjiuwen_sdk_gateway_delegates_to_invoke_agent(tmp_path):
    from research.llm_gateway import resolve_config
    from research.paper_agent import OpenJiuwenSDKGateway

    calls = []

    async def fake_invoke(config, messages, max_tokens, on_response):
        calls.append({'model': config['model'], 'max_tokens': max_tokens, 'n_msgs': len(messages)})
        usage = {'input_tokens': 40, 'output_tokens': 20, 'total_tokens': 60}
        on_response('{"ok": true}', usage, messages)
        return '{"ok": true}'

    cfg = {**resolve_config(model='deepseek-chat'), 'api_key': 'sk-test'}
    gw = OpenJiuwenSDKGateway(cfg, tmp_path / 'ev', max_budget_usd=0.50)
    with patch('research.agent_invocation.invoke_agent', side_effect=fake_invoke):
        out = asyncio.run(gw.call([{'role': 'user', 'content': 'ping'}], tag='test_sdk', max_tokens=64))
    assert out['output'] == '{"ok": true}'
    assert out['usage']['total_tokens'] == 60
    assert len(calls) == 1
    assert calls[0]['model'] == 'deepseek-chat'


