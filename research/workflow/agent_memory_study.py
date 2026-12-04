"""Agent bitemporal memory & context-budget study over JiuwenSwarm's VersionedMemoryStore.

Directly exercises the repository's JiuwenSwarm harness extension (versioned_memory.py)
across controlled temporal-update, late-stale-observation, atomic-conflict, and tombstone-
deletion regimes under bounded proxy-token budgets. Deterministic, zero-network, auditable.
"""
import importlib.util
import json
import random
import time
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

from research.artifacts import digest, file_digest, save_json
from research.upstream_paths import upstream_module
from .acceptance import StructuredAcceptance
from .gates import PilotGate

SEEDS = (202601, 202602, 202603, 202604, 202605)
BUDGETS = (128, 256, 512)
POLICIES = ('full', 'recent', 'lexical', 'bm25', 'no_time', 'no_conflict', 'versioned')
REGIMES = ('temporal_update', 'late_stale_observation', 'conflict_preservation', 'tombstone_deletion')
TASKS_PER_REGIME_PER_SEED = 9  # 9 * 4 = 36 tasks per seed -> 180 tasks across 5 seeds


def _load_versioned_memory():
    path = upstream_module('versioned_memory.py')
    spec = importlib.util.spec_from_file_location('jiuwenswarm_versioned_memory', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, path


def _proxy_tokens(text: str) -> int:
    """Deterministic whitespace/punctuation proxy token counter (matches cl100k order of magnitude)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _generate_episode(seed: int, regime: str, index: int):
    rng = random.Random(seed * 1000 + REGIMES.index(regime) * 100 + index)
    entity = f'svc-{seed % 100}-{index:02d}'
    attrs = ['endpoint', 'timeout', 'owner']
    target_attr = attrs[index % len(attrs)]
    other_attr = attrs[(index + 1) % len(attrs)]
    records = []
    rec_num = 0

    def add(ent, attr, val, valid_at, observed_at, op='set'):
        nonlocal rec_num
        rec_num += 1
        rid = f'{entity}-r{rec_num:03d}'
        records.append({
            'id': rid, 'entity': ent, 'attribute': attr, 'value': val,
            'valid_at': valid_at, 'observed_at': observed_at, 'operation': op,
        })
        return rid

    # Background distractors from sibling services to stress context budgets
    for d in range(14):
        other_ent = f'svc-dist-{d:02d}'
        add(other_ent, attrs[d % 3], f'val-{rng.randint(100, 999)}',
            valid_at=rng.randint(1, 15), observed_at=rng.randint(1, 15))

    # Auxiliary attribute for the queried entity
    aux_id = add(entity, other_attr, f'aux-{rng.randint(10, 99)}', valid_at=2, observed_at=2)
    as_of, known_at = 10, 12
    stale_ids = []
    required_ids = []
    conflict_ids = []

    if regime == 'temporal_update':
        old_id = add(entity, target_attr, 'v1-old', valid_at=3, observed_at=3)
        new_id = add(entity, target_attr, 'v2-current', valid_at=8, observed_at=8)
        future_id = add(entity, target_attr, 'v3-future', valid_at=15, observed_at=9)
        stale_ids = [old_id, future_id]
        required_ids = [new_id, aux_id]
    elif regime == 'late_stale_observation':
        # Newer valid_at arrives earlier; older valid_at arrives later in observation log
        new_id = add(entity, target_attr, 'v2-valid8', valid_at=8, observed_at=4)
        late_old = add(entity, target_attr, 'v1-late-stale', valid_at=2, observed_at=11)
        unobs = add(entity, target_attr, 'v3-unobserved', valid_at=9, observed_at=20)
        stale_ids = [late_old, unobs]
        required_ids = [new_id, aux_id]
    elif regime == 'conflict_preservation':
        old_id = add(entity, target_attr, 'v0-base', valid_at=2, observed_at=2)
        c1 = add(entity, target_attr, 'alpha-branch', valid_at=7, observed_at=7)
        c2 = add(entity, target_attr, 'beta-branch', valid_at=7, observed_at=9)
        stale_ids = [old_id]
        required_ids = [c1, c2, aux_id]
        conflict_ids = [c1, c2]
    else:  # tombstone_deletion
        old_id = add(entity, target_attr, 'v1-active', valid_at=3, observed_at=3)
        del_id = add(entity, target_attr, None, valid_at=9, observed_at=9, op='delete')
        stale_ids = [old_id]
        required_ids = [del_id, aux_id]

    # Add trailing distractors so 'recent' window misses early valid records
    for d in range(6):
        add(f'svc-tail-{d:02d}', attrs[d % 3], f'tail-{rng.randint(100, 999)}',
            valid_at=10, observed_at=12)

    query = {
        'entity': entity,
        'attributes': [target_attr, other_attr],
        'as_of': as_of,
        'known_at': known_at,
        'question': f'What are {target_attr} and {other_attr} for {entity} as of t={as_of} known at k={known_at}?',
    }
    return {
        'task_id': f's{seed}:{regime}:{index:02d}',
        'seed': seed,
        'regime': regime,
        'records': records,
        'query': query,
        'required_ids': required_ids,
        'stale_ids': stale_ids,
        'conflict_ids': conflict_ids,
    }


class AgentMemoryStudy:
    """Deterministic benchmark of JiuwenSwarm bitemporal memory & context-budget policies."""
    name = 'agent-memory-bitemporal-v1'
    version = '1'

    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.root = self.directory / 'experiments' / 'agent_memory'

    def prepare(self):
        vm, vm_path = _load_versioned_memory()
        tasks = [
            _generate_episode(seed, regime, idx)
            for seed in SEEDS
            for regime in REGIMES
            for idx in range(TASKS_PER_REGIME_PER_SEED)
        ]
        data_dir = self.directory / 'data' / 'agent_memory'
        data_dir.mkdir(parents=True, exist_ok=True)
        tasks_path = data_dir / 'episodes.json'
        save_json(tasks_path, tasks)
        acceptance = StructuredAcceptance(
            target_metric='evidence_exact_recall',
            metric_direction='higher_is_better',
            min_delta=0.10,
            baseline_method='bm25',
            strong_baseline_reference='full',
            out_of_pool_domination_margin=0.25,
            require_ci_positive=False,
            allow_pivot=False,
            notes='Bitemporal versioned memory must outperform lexical/BM25 retrieval at matched proxy budgets without exceeding full-history leakage.',
        )
        manifest = {
            'adapter': self.name,
            'version': self.version,
            'dataset': file_digest(tasks_path),
            'tasks_path': tasks_path.relative_to(self.directory).as_posix(),
            'versioned_memory_source': str(vm_path.name),
            'versioned_memory_sha256': file_digest(vm_path),
            'seeds': list(SEEDS),
            'budgets': list(BUDGETS),
            'policies': list(POLICIES),
            'regimes': list(REGIMES),
            'split': {'dev_seeds': [SEEDS[0]], 'test_seeds': list(SEEDS[1:])},
            'methods': list(POLICIES),
            'metrics': ['evidence_exact_recall', 'conflict_preservation_rate', 'stale_leakage_rate',
                        'mean_proxy_tokens', 'compression_ratio'],
            'acceptance': acceptance.notes,
            'acceptance_contract': acceptance.to_dict(),
            'task_count': len(tasks),
        }
        save_json(data_dir / 'manifest.json', manifest)
        return manifest

    def _eval_tasks(self, tasks, budgets):
        vm, _ = _load_versioned_memory()
        rows = []
        for task in tasks:
            store = vm.VersionedMemoryStore(task['records'])
            records = store.records
            req = set(task['required_ids'])
            stale = set(task['stale_ids'])
            conf = set(task['conflict_ids'])
            for budget in budgets:
                for policy in POLICIES:
                    sel = vm.select_records(records, task['query'], policy, budget, _proxy_tokens)
                    chosen = set(sel['record_ids'])
                    # Admissible recall: all required current records selected AND zero disallowed stale/future records
                    admissible_exact = int(req <= chosen and len(chosen & stale) == 0)
                    recall_any = int(req <= chosen)
                    stale_leaked = int(len(chosen & stale) > 0)
                    conflict_preserved = int(conf <= chosen) if conf else None
                    rows.append({
                        'task_id': task['task_id'],
                        'seed': task['seed'],
                        'regime': task['regime'],
                        'budget': budget,
                        'policy': policy,
                        'admissible_exact': admissible_exact,
                        'required_covered': recall_any,
                        'stale_leaked': stale_leaked,
                        'conflict_preserved': conflict_preserved,
                        'proxy_tokens': sel['proxy_tokens'],
                        'selected_count': len(sel['record_ids']),
                    })
        return rows

    def pilot(self, protocol):
        tasks = json.loads((self.directory / protocol['tasks_path']).read_text(encoding='utf-8'))
        dev_seed = protocol['split']['dev_seeds'][0]
        dev_tasks = [t for t in tasks if t['seed'] == dev_seed]
        rows = self._eval_tasks(dev_tasks, budgets=(256,))
        by_pol = {}
        for pol in ('versioned', 'bm25', 'full'):
            sub = [r for r in rows if r['policy'] == pol]
            by_pol[pol] = float(np.mean([r['admissible_exact'] for r in sub]))
        contract = protocol.get('acceptance_contract') or {}
        probe = {
            'candidate_metric': by_pol['versioned'],
            'baseline_metric': by_pol['bm25'],
            'out_of_pool_metric': by_pol['full'],
            'out_of_pool_name': 'full_history_unbounded',
            'execution_health': True,
            'diagnostics': {'dev_tasks': len(dev_tasks), 'budget': 256, 'policy_scores': by_pol},
        }
        decision = PilotGate.evaluate(probe, contract, allow_pivot=False)
        return {
            'passed': decision.passed,
            'decision': decision.decision,
            'reason': decision.reason,
            'metrics': decision.metrics,
            'diagnostics': decision.diagnostics,
            'acceptance_contract': contract,
        }

    def run(self, protocol):
        self.root.mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        tasks = json.loads((self.directory / protocol['tasks_path']).read_text(encoding='utf-8'))
        test_seeds = set(protocol['split']['test_seeds'])
        test_tasks = [t for t in tasks if t['seed'] in test_seeds]
        rows = self._eval_tasks(test_tasks, budgets=BUDGETS)
        rows_path = self.root / 'rows.json'
        save_json(rows_path, rows)
        rows_sha = digest(rows)
        resources = {
            'api_calls': 0,
            'wall_seconds': round(time.perf_counter() - started, 4),
            'evaluated_conditions': len(rows),
            'test_tasks': len(test_tasks),
            'seeds': list(protocol['split']['test_seeds']),
        }
        save_json(self.root / 'results.json', {'rows': rows, 'rows_sha256': rows_sha, 'resources': resources})
        return {
            'rows': rows,
            'rows_sha256': rows_sha,
            'files': [rows_path.relative_to(self.directory).as_posix()],
            'resources': resources,
        }

    def analyze(self, protocol):
        saved = json.loads((self.root / 'results.json').read_text(encoding='utf-8'))
        rows = saved['rows']
        if digest(rows) != saved['rows_sha256']:
            raise ValueError('Saved agent_memory result rows changed')
        metrics = []
        full_tokens_by_budget = {}
        for budget in BUDGETS:
            full_rows = [r for r in rows if r['budget'] == budget and r['policy'] == 'full']
            full_tokens_by_budget[budget] = float(np.mean([r['proxy_tokens'] for r in full_rows])) if full_rows else 1.0
        for budget in BUDGETS:
            for policy in POLICIES:
                sub = [r for r in rows if r['budget'] == budget and r['policy'] == policy]
                conf_sub = [r['conflict_preserved'] for r in sub if r['conflict_preserved'] is not None]
                mean_tok = float(np.mean([r['proxy_tokens'] for r in sub]))
                metrics.append({
                    'budget': budget,
                    'policy': policy,
                    'n_tasks': len(sub),
                    'evidence_exact_recall': round(float(np.mean([r['admissible_exact'] for r in sub])), 4),
                    'required_coverage': round(float(np.mean([r['required_covered'] for r in sub])), 4),
                    'stale_leakage_rate': round(float(np.mean([r['stale_leaked'] for r in sub])), 4),
                    'conflict_preservation_rate': round(float(np.mean(conf_sub)), 4) if conf_sub else 0.0,
                    'mean_proxy_tokens': round(mean_tok, 2),
                    'compression_ratio': round(mean_tok / max(full_tokens_by_budget[budget], 1e-9), 4),
                })

        fig_dir = self.directory / 'figures'
        fig_dir.mkdir(parents=True, exist_ok=True)
        figures = self._plot_figures(metrics, fig_dir)

        primary_b256 = [m for m in metrics if m['budget'] == 256]
        table_rows = [
            [m['policy'], f"{m['evidence_exact_recall']:.4f}", f"{m['conflict_preservation_rate']:.4f}",
             f"{m['stale_leakage_rate']:.4f}", f"{m['mean_proxy_tokens']:.2f}", f"{m['compression_ratio']:.4f}"]
            for m in primary_b256
        ]
        tables = [{
            'section': 'Results',
            'caption': 'Evidence admissibility, atomic conflict preservation, stale leakage, and proxy token usage at budget 256 across 144 held-out bitemporal agent memory tasks.',
            'columns': ['Policy', 'Admissible Recall', 'Conflict Pres.', 'Stale Leakage', 'Proxy Tokens', 'Token Ratio'],
            'rows': table_rows,
        }]
        scope = {
            'saved_rows': len(rows),
            'regimes': len(REGIMES),
            'test_tasks': len({r['task_id'] for r in rows}),
            'seeds': len(protocol['split']['test_seeds']),
            'budgets': list(BUDGETS),
            'policies': len(POLICIES),
        }
        return {
            'metrics': metrics,
            'tables': tables,
            'figures': figures,
            'scope': scope,
            'claims': [
                'Measured admissible evidence recall and stale-fact leakage directly on JiuwenSwarm VersionedMemoryStore.',
                'Measured atomic conflict preservation and proxy-token compression across three context budgets.',
            ],
            'limitations': [
                'Controlled structured-record benchmark; free-text fact extraction from raw dialogue is not evaluated here.',
                'Proxy token budgets use a deterministic character-ratio counter rather than vendor billing tokens.',
                'Offline deterministic replay measures evidence selection layer directly without live LLM answering noise.',
            ],
            'rows_hash': saved['rows_sha256'],
        }

    def _plot_figures(self, metrics, fig_dir: Path):
        # Figure 1: Admissible recall across budgets by policy
        fig1_path = fig_dir / 'figure-1.png'
        fig, ax = plt.subplots(figsize=(7.4, 4.0))
        focus_policies = ('recent', 'lexical', 'bm25', 'no_time', 'no_conflict', 'versioned')
        x = np.arange(len(BUDGETS))
        width = 0.13
        for idx, pol in enumerate(focus_policies):
            vals = [next(m['evidence_exact_recall'] for m in metrics if m['budget'] == b and m['policy'] == pol)
                    for b in BUDGETS]
            ax.bar(x + (idx - 2.5) * width, vals, width, label=pol)
        ax.set_xticks(x)
        ax.set_xticklabels([f'B={b}' for b in BUDGETS])
        ax.set_ylim(0, 1.22)
        ax.set_ylabel('Admissible Evidence Exact Recall')
        ax.set_title('Bitemporal Agent Memory Admissibility Across Context Budgets', pad=10)
        ax.legend(loc='upper center', bbox_to_anchor=(0.5, 0.99), ncol=6, fontsize=7.8, frameon=False)
        ax.grid(axis='y', linestyle='--', alpha=0.4)
        ax.set_axisbelow(True)
        fig.tight_layout()
        fig.savefig(fig1_path, dpi=200)
        plt.close(fig)

        # Figure 2: Token vs Admissible Recall tradeoff at B=256 (explicit non-overlapping label offsets)
        fig2_path = fig_dir / 'figure-2.png'
        fig, ax = plt.subplots(figsize=(7.4, 4.0))
        b256 = [m for m in metrics if m['budget'] == 256]
        offsets = {
            'versioned': (10, -2),
            'no_conflict': (10, -2),
            'no_time': (10, -2),
            'bm25': (16, 22),
            'lexical': (16, 4),
            'recent': (16, -15),
            'full': (-65, 16),
        }
        for m in b256:
            pol = m['policy']
            ax.scatter(m['mean_proxy_tokens'], m['evidence_exact_recall'], s=75, zorder=3)
            dx, dy = offsets.get(pol, (8, 4))
            arrow = dict(arrowstyle='-', color='#94A3B8', lw=0.7) if pol in ('bm25', 'lexical', 'recent', 'full') else None
            ax.annotate(f"{pol} ({m['mean_proxy_tokens']:.1f}, {m['evidence_exact_recall']:.2f})",
                        (m['mean_proxy_tokens'], m['evidence_exact_recall']),
                        textcoords='offset points', xytext=(dx, dy), fontsize=8, arrowprops=arrow)
        ax.set_xlabel('Mean Proxy Tokens Injected')
        ax.set_ylabel('Admissible Evidence Exact Recall')
        ax.set_title('Context Efficiency vs Admissible Recall (Budget = 256)', pad=10)
        ax.set_xlim(0, 860)
        ax.set_ylim(-0.10, 1.12)
        ax.grid(True, linestyle='--', alpha=0.4)
        ax.set_axisbelow(True)
        fig.tight_layout()
        fig.savefig(fig2_path, dpi=200)
        plt.close(fig)

        return [
            {'section': 'Results', 'path': fig1_path.relative_to(self.directory).as_posix(),
             'sha256': file_digest(fig1_path),
             'caption': 'Admissible evidence exact recall across proxy token budgets (128, 256, 512) on 144 held-out bitemporal agent memory tasks.'},
            {'section': 'Results', 'path': fig2_path.relative_to(self.directory).as_posix(),
             'sha256': file_digest(fig2_path),
             'caption': 'Injected proxy tokens versus admissible evidence recall at budget 256, comparing VersionedMemoryRail policies against lexical, BM25, recency, and unbounded full history.'},
        ]
