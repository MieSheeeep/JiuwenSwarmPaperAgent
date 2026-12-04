"""Generate cohesive high-DPI (300 DPI) matplotlib charts for Group 6 Defense PPT v2.

All metrics are strictly derived from real verified runs in the repository:
- agent_memory deterministic benchmark (144 held-out tasks, 3,024 conditions, VersionedMemoryStore)
- Historical audited ledgers documented in resource_report.md and external_reviews/
"""
from pathlib import Path
import json
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / 'docs' / 'assets' / 'defense_v2'
OUT_DIR.mkdir(parents=True, exist_ok=True)

# Unified Defense Palette
NAVY = '#0F294A'
BLUE = '#0066B3'
CYAN = '#0097A7'
EMERALD = '#0D9488'
AMBER = '#D97706'
CORAL = '#D94848'
SLATE = '#475569'
LIGHT_GRAY = '#E2E8F0'
BG = '#FFFFFF'

plt.rcParams.update({
    'font.sans-serif': ['Microsoft YaHei', 'SimHei', 'Segoe UI', 'DejaVu Sans'],
    'axes.unicode_minus': False,
    'axes.edgecolor': '#CBD5E1',
    'axes.linewidth': 0.9,
    'figure.facecolor': BG,
    'axes.facecolor': BG,
})


def load_agent_memory_metrics():
    live_path = REPO_ROOT / 'runtime' / 'ppt_metrics_run' / 'evidence' / 'summary.json'
    if live_path.is_file():
        return json.loads(live_path.read_text(encoding='utf-8'))['metrics']
    # Fallback: run deterministic benchmark directly if runtime folder was cleaned
    import tempfile
    from research.workflow.agent_memory_study import AgentMemoryStudy
    with tempfile.TemporaryDirectory() as tmp:
        study = AgentMemoryStudy(Path(tmp))
        design = study.prepare()
        exp = study.execute(design)
        return study.analyze(exp, design)['metrics']


def make_chart1_memory_main(metrics):
    b256 = {m['policy']: m for m in metrics if m['budget'] == 256}
    order = ['versioned', 'no_conflict', 'no_time', 'bm25', 'lexical', 'recent', 'full']
    labels = [
        'versioned\n(本文双时间)',
        'no_conflict\n(去冲突保留)',
        'no_time\n(去生效时间)',
        'bm25\n(词频检索)',
        'lexical\n(词汇匹配)',
        'recent\n(近期滑窗)',
        'full\n(无界全量)',
    ]
    recall = [b256[p]['evidence_exact_recall'] for p in order]
    conflict = [b256[p]['conflict_preservation_rate'] for p in order]
    stale = [b256[p]['stale_leakage_rate'] for p in order]

    fig, ax = plt.subplots(figsize=(9.2, 4.4), dpi=300)
    x = np.arange(len(order))
    w = 0.25

    bars1 = ax.bar(x - w, recall, w, label='可采纳精确召回率 (越高越好)', color=BLUE, edgecolor='white', linewidth=0.6)
    bars2 = ax.bar(x, conflict, w, label='原子冲突保留率 (越高越好)', color=EMERALD, edgecolor='white', linewidth=0.6)
    bars3 = ax.bar(x + w, stale, w, label='过时事实泄露率 (越低越好)', color=CORAL, edgecolor='white', linewidth=0.6)

    # Highlight versioned column softly
    ax.axvspan(-0.46, 0.46, color='#EFF6FF', zorder=0)

    for bars in (bars1, bars2, bars3):
        for bar in bars:
            h = bar.get_height()
            if h > 0.01:
                ax.text(bar.get_x() + bar.get_width() / 2, h + 0.02, f'{h:.2f}',
                        ha='center', va='bottom', fontsize=8.5, fontweight='bold', color=NAVY)
            else:
                ax.text(bar.get_x() + bar.get_width() / 2, 0.018, '0',
                        ha='center', va='bottom', fontsize=7.5, color='#94A3B8')

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9.2, color=NAVY)
    ax.set_ylim(0, 1.18)
    ax.set_ylabel('比例 (0.00 - 1.00)', fontsize=10, fontweight='bold', color=NAVY)
    ax.set_title('预算 B = 256 Proxy Tokens 下 7 种记忆策略核心指标对比（144 个留出任务）',
                 fontsize=11.8, fontweight='bold', color=NAVY, pad=12)
    ax.grid(axis='y', linestyle='--', alpha=0.45, color='#CBD5E1')
    ax.set_axisbelow(True)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, 1.01), ncol=3, frameon=False, fontsize=9)

    fig.tight_layout()
    fig.savefig(OUT_DIR / 'chart1_memory_main.png', dpi=300)
    plt.close(fig)


def make_chart2_memory_efficiency(metrics):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.6, 4.3), dpi=300, gridspec_kw={'width_ratios': [1.15, 1.0]})

    # Left: Efficiency Pareto scatter at B=256
    b256 = {m['policy']: m for m in metrics if m['budget'] == 256}
    styles = {
        'versioned': (EMERALD, 'D', 130, (12, -16), 'versioned (73.6 tok, 1.00)'),
        'no_conflict': (BLUE, 'o', 90, (12, -4), 'no_conflict (65.2, 0.75)'),
        'no_time': (AMBER, 's', 90, (12, -4), 'no_time (65.4, 0.25)'),
        'bm25': (SLATE, '^', 85, (14, 24), 'bm25 (236.8, 0.00)'),
        'lexical': ('#94A3B8', 'v', 80, (14, 4), 'lexical (236.6, 0.00)'),
        'recent': ('#64748B', 'P', 80, (14, -18), 'recent (236.8, 0.00)'),
        'full': (CORAL, 'X', 110, (-120, 32), 'full 无界全量 (794.4, 0.00*)'),
    }
    ax1.axvspan(0, 130, ymin=0.80, ymax=1.0, color='#ECFDF5', alpha=0.8, zorder=0)
    ax1.text(14, 1.045, '高召回 · 低消耗最优区', fontsize=8.5, fontweight='bold', color=EMERALD)

    for pol, (color, marker, size, offset, text) in styles.items():
        m = b256[pol]
        ax1.scatter(m['mean_proxy_tokens'], m['evidence_exact_recall'], c=color, marker=marker,
                    s=size, edgecolors='white', linewidth=1.0, zorder=4)
        ax1.annotate(text, (m['mean_proxy_tokens'], m['evidence_exact_recall']),
                     xytext=offset, textcoords='offset points', fontsize=8.3,
                     fontweight='bold' if pol == 'versioned' else 'normal',
                     color=NAVY if pol == 'versioned' else SLATE,
                     arrowprops=dict(arrowstyle='-', color='#CBD5E1', lw=0.7) if pol in ('bm25', 'recent', 'full') else None)

    ax1.set_xlim(0, 860)
    ax1.set_ylim(-0.12, 1.13)
    ax1.set_xlabel('平均注入上下文长度（Proxy Tokens）', fontsize=9.8, fontweight='bold', color=NAVY)
    ax1.set_ylabel('可采纳精确召回率', fontsize=9.8, fontweight='bold', color=NAVY)
    ax1.set_title('上下文效率前沿（B=256，较 full 压缩 90.7%）', fontsize=10.8, fontweight='bold', color=NAVY, pad=10)
    ax1.grid(True, linestyle='--', alpha=0.45, color='#CBD5E1')
    ax1.spines['top'].set_visible(False)
    ax1.spines['right'].set_visible(False)

    # Right: Multi-budget stability across B=128, 256, 512
    budgets = [128, 256, 512]
    key_pols = [
        ('versioned', 'versioned (双时间+原子冲突)', EMERALD, '-D'),
        ('no_conflict', 'no_conflict (去原子冲突)', BLUE, '--o'),
        ('no_time', 'no_time (去生效时间)', AMBER, '-.s'),
        ('bm25', 'bm25 (传统词频检索)', CORAL, ':^'),
    ]
    by_bp = {(m['budget'], m['policy']): m['evidence_exact_recall'] for m in metrics}
    xs = np.arange(len(budgets))
    for pol, label, color, fmt in key_pols:
        ys = [by_bp[(b, pol)] for b in budgets]
        ax2.plot(xs, ys, fmt, color=color, linewidth=2.3, markersize=7, label=label)
        for xi, yi in zip(xs, ys):
            is_below = (pol == 'bm25' and xi == 2)
            va = 'top' if is_below else 'bottom'
            dy = -0.055 if is_below else 0.04
            ax2.text(xi, yi + dy, f'{yi:.2f}', ha='center', va=va, fontsize=8.3, fontweight='bold', color=color)

    ax2.set_xticks(xs)
    ax2.set_xticklabels(['B = 128\n(极紧预算)', 'B = 256\n(标准预算)', 'B = 512\n(宽松预算)'], fontsize=9, color=NAVY)
    ax2.set_ylim(-0.08, 1.15)
    ax2.set_ylabel('可采纳精确召回率', fontsize=9.8, fontweight='bold', color=NAVY)
    ax2.set_title('跨预算消融稳定性（3,024 组评测条件）', fontsize=10.8, fontweight='bold', color=NAVY, pad=10)
    ax2.grid(True, linestyle='--', alpha=0.45, color='#CBD5E1')
    ax2.spines['top'].set_visible(False)
    ax2.spines['right'].set_visible(False)
    ax2.legend(loc='center right', bbox_to_anchor=(0.99, 0.50), frameon=True, facecolor='white',
               edgecolor='#E2E8F0', fontsize=8.0)

    fig.tight_layout(w_pad=2.2)
    fig.savefig(OUT_DIR / 'chart2_memory_efficiency.png', dpi=300)
    plt.close(fig)


def make_chart3_historical_progress():
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.4, 4.1), dpi=300, gridspec_kw={'width_ratios': [1.05, 1.0]})

    # Left: External Reviewer Score Progression
    labels = ['R1 长上下文基线\n(合成任务)', 'R3 Pilot 剪枝审计\n(420合成+540实证)']
    scores = [3.7, 4.9]
    colors = ['#64748B', BLUE]
    bars = ax1.bar([0, 1], scores, width=0.46, color=colors, edgecolor='white', linewidth=1.0, zorder=3)

    ax1.axhline(4.21, color=AMBER, linestyle='--', linewidth=1.4, zorder=2)
    ax1.text(-0.50, 4.29, 'ICLR 人类均分 4.21', ha='left', va='bottom', fontsize=8.5, fontweight='bold', color=AMBER)

    ax1.axhline(5.05, color=EMERALD, linestyle=':', linewidth=1.6, zorder=2)
    ax1.text(-0.50, 5.13, 'FARS 标杆均分 5.05', ha='left', va='bottom', fontsize=8.5, fontweight='bold', color=EMERALD)

    ax1.text(0, 3.7 - 0.35, '3.7 / 10', ha='center', va='center', fontsize=11.2, fontweight='bold', color='white')
    ax1.text(1, 4.9 - 0.38, '4.9 / 10', ha='center', va='center', fontsize=11.5, fontweight='bold', color='white')

    ax1.annotate('+1.2 分跃升\n两项核心维度 +1', xy=(1.0, 4.96), xytext=(0.75, 5.95),
                 ha='center', fontsize=8.8, fontweight='bold', color=BLUE,
                 bbox=dict(boxstyle='round,pad=0.35', facecolor='#EFF6FF', edgecolor=BLUE, lw=0.9),
                 arrowprops=dict(arrowstyle='->', color=BLUE, lw=1.2))

    ax1.set_xticks([0, 1])
    ax1.set_xticklabels(labels, fontsize=9.3, color=NAVY)
    ax1.set_xlim(-0.55, 1.50)
    ax1.set_ylim(0, 6.8)
    ax1.set_ylabel('Stanford Agentic Reviewer 评分', fontsize=9.5, fontweight='bold', color=NAVY)
    ax1.set_title('外部 AI 盲审得分演进（ICLR 10 分制）', fontsize=10.8, fontweight='bold', color=NAVY, pad=10)
    ax1.grid(axis='y', linestyle='--', alpha=0.4, color='#CBD5E1')
    ax1.spines['top'].set_visible(False)
    ax1.spines['right'].set_visible(False)

    # Right: R2 PilotGate Early Pruning MSE + Token Savings
    conds = ['候选方案\n(线性缺失插补)', '池外强基线\n(HistGradientBoosting)']
    mses = [0.3901, 0.0498]
    bars2 = ax2.bar([0, 1], mses, width=0.42, color=[CORAL, EMERALD], edgecolor='white', zorder=3)
    for b, v in zip(bars2, mses):
        ax2.text(b.get_x() + b.get_width() / 2, v + 0.015, f'MSE = {v:.4f}',
                 ha='center', va='bottom', fontsize=10, fontweight='bold', color=NAVY)

    ax2.annotate('差距 0.3403 > 0.05 阈值\n触发 no_go / pruned 早停\n仅耗 8,531 Token（相对10万省91.5%）',
                 xy=(0.22, 0.28), xytext=(0.98, 0.29), ha='center', fontsize=8.3, fontweight='bold', color='#991B1B',
                 bbox=dict(boxstyle='round,pad=0.42', facecolor='#FEF2F2', edgecolor=CORAL, lw=0.9),
                 arrowprops=dict(arrowstyle='->', color=CORAL, lw=1.2))

    ax2.set_xticks([0, 1])
    ax2.set_xticklabels(conds, fontsize=9.3, color=NAVY)
    ax2.set_xlim(-0.48, 1.68)
    ax2.set_ylim(0, 0.49)
    ax2.set_ylabel('开发集探针 MSE（越低越好）', fontsize=9.5, fontweight='bold', color=NAVY)
    ax2.set_title('R2 特征缺失探针止损实测（PilotGate）', fontsize=10.8, fontweight='bold', color=NAVY, pad=10)
    ax2.grid(axis='y', linestyle='--', alpha=0.4, color='#CBD5E1')
    ax2.spines['top'].set_visible(False)
    ax2.spines['right'].set_visible(False)

    fig.tight_layout(w_pad=2.2)
    fig.savefig(OUT_DIR / 'chart3_historical_progress.png', dpi=300)
    plt.close(fig)


def make_chart4_resource_comparison():
    fig, ax = plt.subplots(figsize=(9.6, 4.0), dpi=300)

    items = [
        ('FARS 赛题标杆\n(160卡集群 · 单篇均值)', 114_000_000, CORAL, '1.14 亿 Token (~$1,000)'),
        ('R6 Pilot剪枝审计 (4.9分)\n(17次调用 · 含选题/评审/写作)', 436_410, BLUE, '436,410 Token（降 261x）'),
        ('R3 统一框架写作与冷审\n(12次新调用 + 复用实验)', 275_319, CYAN, '275,319 Token（降 414x）'),
        ('R1 长上下文配置基线\n(131次调用 · 55.1s)', 114_297, '#3B82F6', '114,297 Token（降 997x）'),
        ('R4 手写数字抗干扰研究\n(本地CPU训练 + 6次写作)', 84_129, '#0284C7', '84,129 Token（降 1,355x）'),
        ('R5 特征缺失探针早停\n(12次调用 · 触发剪枝)', 8_531, EMERALD, '8,531 Token（降 13,363x）'),
    ]
    items.reverse()
    labels = [x[0] for x in items]
    vals = [x[1] for x in items]
    colors = [x[2] for x in items]
    notes = [x[3] for x in items]

    y = np.arange(len(items))
    ax.barh(y, vals, height=0.58, color=colors, edgecolor='white', linewidth=0.8, zorder=3)
    ax.set_xscale('log')
    ax.set_xlim(1_000, 1_500_000_000)

    for yi, v, note in zip(y, vals, notes):
        ax.text(v * 1.25, yi, note, va='center', ha='left', fontsize=8.8,
                fontweight='bold' if v in (114_000_000, 436_410, 8_531) else 'normal',
                color=NAVY)

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.9, color=NAVY)
    ax.set_xlabel('总 Token 消耗（对数坐标 · 越低越经济）', fontsize=9.8, fontweight='bold', color=NAVY)
    ax.set_title('全口径实测资源消耗与赛题标杆 FARS 对比（降低 2–4 个数量级）',
                 fontsize=11.5, fontweight='bold', color=NAVY, pad=10)
    ax.grid(axis='x', which='major', linestyle='--', alpha=0.45, color='#CBD5E1')
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)

    fig.tight_layout()
    fig.savefig(OUT_DIR / 'chart4_resource_comparison.png', dpi=300)
    plt.close(fig)


if __name__ == '__main__':
    metrics = load_agent_memory_metrics()
    make_chart1_memory_main(metrics)
    make_chart2_memory_efficiency(metrics)
    make_chart3_historical_progress()
    make_chart4_resource_comparison()
    print('Charts generated in:', OUT_DIR)
