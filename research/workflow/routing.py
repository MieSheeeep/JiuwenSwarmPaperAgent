"""把选中的研究候选路由到已注册的离线实验执行器。

路由是「现在就能跑」与「需要新写实验代码」之间的边界：只有映射到内置
确定性执行器的候选才标记 executable 并生成 protocol；否则停在
implementation_required，输出可执行规格书，绝不虚构实验结果。
"""
from datetime import datetime, timezone

EXECUTORS = {
    'agent_memory': {
        'adapter': 'agent-memory-bitemporal-v1',
        'profile': 'research.paper_agent:AgentMemoryPaperProfile',
        'protocol_file': 'agent_memory_protocol.json',
        'keywords': ('agent_memory', 'bitemporal', 'versioned', 'tombstone', 'context_budget'),
        'capability': 'bitemporal agent memory & context-budget evaluation over JiuwenSwarm VersionedMemoryStore',
    },
    'pilot_pruning': {
        'adapter': 'pilot-pruning-audit-v1',
        'profile': 'research.workflow.pilot_pruning_profile:PilotPruningProfile',
        'protocol_file': 'frozen_protocol.json',
        'keywords': ('pilot', 'prun', 'defer', 'decision', 'cost', 'interval'),
        'capability': 'fixed-look paired categorical audit with deferral costs',
    },
    'missingness': {
        'adapter': 'missingness-probe-v1',
        'profile': 'research.workflow.missingness_profile:MissingnessProfile',
        'protocol_file': 'missingness_protocol.json',
        'keywords': ('missing', 'imputation', 'feature', 'missingness'),
        'capability': 'feature-missingness probe with early stopping',
    },
    'digits': {
        'adapter': 'digits-reliability-v1',
        'profile': 'research.workflow.digits_profile:DigitsProfile',
        'protocol_file': 'digits_protocol.json',
        'keywords': ('digit', 'signal', 'reliability', 'noise'),
        'capability': 'digits reliability study on frozen features',
    },
    'generic': {
        'adapter': 'generic-research-v1',
        'profile': 'research.workflow.profile:ConnectedProfile',
        'protocol_file': 'protocol.json',
        'keywords': ('generic', 'retrieval', 'memory', 'context'),
        'capability': 'generic registered research profile',
    },
}

ORDER = tuple(EXECUTORS)


def _text(candidate, *keys):
    return ' '.join(str(candidate.get(key, '')) for key in keys).lower()


def score_candidate(candidate, study):
    """候选与执行器的匹配分：显式 study 记 5 分，关键词每命中一个记 1 分。"""
    hits = sum(1 for word in EXECUTORS[study]['keywords'] if word in _text(
        candidate, 'title', 'hypothesis', 'theoretical_delta', 'keywords'))
    score = hits
    if candidate.get('study') == study:
        score += 5
    return score


def rank_candidates(candidates, *, preferred_study=None):
    if not candidates:
        raise ValueError('At least one candidate is required for routing')
    rows = []
    for candidate in candidates:
        scores = {study: score_candidate(candidate, study) for study in ORDER}
        if preferred_study in scores:
            scores[preferred_study] += 5
        best = max(ORDER, key=lambda study: (scores[study], -ORDER.index(study)))
        rows.append({'candidate': candidate, 'study': best, 'score': scores[best], 'scores': scores})
    rows.sort(key=lambda row: (-row['score'], ORDER.index(row['study'])))
    return rows


def _protocol(study, candidate, sources):
    executor = EXECUTORS[study]
    return {
        'protocol_id': study + '-v1',
        'routing_status': 'executable',
        'study': study,
        'adapter': executor['adapter'],
        'profile': executor['profile'],
        'capability': executor['capability'],
        'candidate_id': candidate.get('candidate_id') or candidate.get('id'),
        'research_question': candidate.get('title', ''),
        'hypothesis': candidate.get('hypothesis', ''),
        'source_ids': list(candidate.get('source_ids') or []),
        'available_source_ids': [source['id'] for source in sources],
        'offline': True,
        'created_at': datetime.now(timezone.utc).isoformat(),
    }


def _method_program(candidate, ranking):
    return {
        'program_id': 'method-program-v1',
        'routing_status': 'implementation_required',
        'candidate_id': candidate.get('candidate_id') or candidate.get('id'),
        'research_question': candidate.get('title', ''),
        'hypothesis': candidate.get('hypothesis', ''),
        'source_ids': list(candidate.get('source_ids') or []),
        'interface': 'select(question, passages, budget) -> list[str]',
        'required_implementation': [
            '定义一个可独立执行的实验协议，并冻结数据、种子与预算',
            '实现与现有三种执行器不同的方法代码，附单元测试',
            '给出可机器判定的接受/拒绝标准与失败回退',
        ],
        'blocked_reason': '候选方法超出内置执行器能力范围，M1 不生成任何实验结果。',
        'ranking': [{'candidate_id': row['candidate'].get('candidate_id') or row['candidate'].get('id'),
                     'study': row['study'], 'score': row['score']} for row in ranking],
        'created_at': datetime.now(timezone.utc).isoformat(),
    }


def route(candidates, *, preferred_study=None, sources=()):
    """返回路由决策；executable 时带 protocol，否则带 method_program。"""
    ranking = rank_candidates(candidates, preferred_study=preferred_study)
    winner = ranking[0]
    study, score = winner['study'], winner['score']
    executable = score >= 5
    decision = {
        'routing_status': 'executable' if executable else 'implementation_required',
        'executor': study if executable else None,
        'adapter': EXECUTORS[study]['adapter'] if executable else None,
        'candidate_id': winner['candidate'].get('candidate_id') or winner['candidate'].get('id'),
        'score': score,
        'ranking': [{'candidate_id': row['candidate'].get('candidate_id') or row['candidate'].get('id'),
                     'study': row['study'], 'score': row['score']} for row in ranking],
        'fallback_reasons': [] if executable else ['no_registered_executor_match'],
        'protocol': _protocol(study, winner['candidate'], sources) if executable else None,
        'method_program': None if executable else _method_program(winner['candidate'], ranking),
    }
    return decision