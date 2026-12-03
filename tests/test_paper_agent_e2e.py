"""M3 端到端集成：完整交付物、四层质检与 implementation_required 安全门禁。"""
import asyncio
import json
from pathlib import Path

import pytest

from research.paper_agent import generate

pytestmark = pytest.mark.e2e_offline

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'sample_literature_pack.json'
DELIVERABLES = ('paper.md', 'paper.tex', 'iclr2026_conference.sty', 'references.json',
                'evidence/results.jsonl', 'evidence/summary.json',
                'evidence/analysis_register.json', 'evidence/claim_register.json',
                'review/cold_review.json', 'review/revision_diff.json', 'review/review_report.json',
                'verification/verification_report.json', 'generation_trace.json',
                'GENERATION_REPORT.md')


def test_full_pipeline_deliverables_and_verification(tmp_path):
    output = tmp_path / 'run'
    result = asyncio.run(generate(study='pilot_pruning', literature_file=str(FIXTURE),
                                  output_dir=str(output)))
    assert result['status'] == 'completed'
    for relative in DELIVERABLES:
        path = output / relative
        assert path.is_file() and path.stat().st_size > 0, relative
    figures = [p for p in (output / 'figures').glob('*') if p.suffix in ('.png', '.pdf')]
    assert figures, 'at least one generated figure is required'
    report = json.loads((output / 'verification/verification_report.json').read_text(encoding='utf-8'))
    assert report['overall_status'] in ('PASS', 'PASS_WITH_WARNINGS')
    assert report['summary_metrics']['layers_total'] == 4
    assert set(report['layers']) == {'L1_evidence_stats', 'L2_abstract',
                                     'L3_review_compliance', 'L4_publication_audit'}
    trace = json.loads((output / 'generation_trace.json').read_text(encoding='utf-8'))
    assert trace['verification'] == report['overall_status']
    assert trace['pdf_compile_mode'] == 'tex_only'
    narrative = (output / 'GENERATION_REPORT.md').read_text(encoding='utf-8')
    assert '四层自动化质检' in narrative and 'overall' not in narrative.split('四层自动化质检')[1][:30]


def test_out_of_scope_topic_triggers_implementation_required(tmp_path):
    pack = {
        'schema': 'literature-pack/v1',
        'topic': 'Learned reranking for agent memory retrieval',
        'sources': [
            {'id': 'p1', 'title': 'Budgeted memory retrieval for agents', 'authors': ['A'],
             'published': '2024', 'url': 'https://arxiv.org/abs/2401.00001',
             'reading_scope': 'abstract',
             'abstract': 'Lexical retrieval leaves relevance on the table when memory grows.'},
            {'id': 'p2', 'title': 'Cold review of agent manuscripts', 'authors': ['B'],
             'published': '2024', 'url': 'https://arxiv.org/abs/2401.00002',
             'reading_scope': 'abstract',
             'abstract': 'Independent review catches scope drift in generated manuscripts.'}],
        'candidates': [
            {'candidate_id': 'x1', 'title': 'Train a neural cross-encoder reranker',
             'hypothesis': 'A trained reranker improves memory retrieval over lexical baselines.',
             'theoretical_delta': 'Requires a new neural model and new labelled training data.',
             'study': 'external', 'keywords': ['neural', 'reranker'],
             'source_ids': ['p1', 'p2'], 'feasibility_score': 4.0,
             'novelty_score': 4.0, 'significance_score': 4.0}]}
    pack_path = tmp_path / 'external_pack.json'
    pack_path.write_text(json.dumps(pack, ensure_ascii=False), encoding='utf-8')
    output = tmp_path / 'gate'
    result = asyncio.run(generate(study='external', literature_file=str(pack_path),
                                  output_dir=str(output)))
    assert result['status'] == 'implementation_required'
    method = json.loads((output / 'method_program.json').read_text(encoding='utf-8'))
    assert method['routing_status'] == 'implementation_required'
    assert not (output / 'paper.md').exists()