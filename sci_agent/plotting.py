"""Render the recorded experiment graph as a print-resolution PNG."""

from .offline_experiment import Canvas

FONT_FALLBACK = ["Microsoft YaHei", "SimHei", "PingFang SC", "Hiragino Sans GB",
                 "Noto Sans CJK SC", "WenQuanYi Micro Hei", "DejaVu Sans"]
STAGE_TITLES_ZH = {"initial_impl": "初始实现", "baseline_tuning": "基线调优",
                   "creative_research": "核心研究", "ablation_and_plotting": "消融出图"}


def plot_tree(path, tree, language="en"):
    """Render the search graph with matplotlib when available, else the stdlib canvas."""
    try:
        _plot_tree_matplotlib(path, tree, language)
    except Exception:
        _plot_tree_canvas(path, tree)


def _plot_tree_matplotlib(path, tree, language):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = FONT_FALLBACK
    plt.rcParams["axes.unicode_minus"] = False
    height = max(6.0, 1.4 + 0.75 * len(tree.nodes))
    fig, axis = plt.subplots(figsize=(10, height), dpi=150)
    axis.set_axis_off()
    stages = {stage["id"]: index for index, stage in enumerate(tree.stages)}
    stage_names = (STAGE_TITLES_ZH if language == "zh" else
                   {"initial_impl": "INITIAL", "baseline_tuning": "BASELINE",
                    "creative_research": "RESEARCH", "ablation_and_plotting": "ABLATION"})
    for stage, index in stages.items():
        axis.text(index, 0.35, stage_names.get(stage, stage), ha="center", va="bottom",
                  fontsize=10, color="#172920")
    grouped = {}
    for node in tree.nodes:
        grouped.setdefault(node.stage, []).append(node)
    points = {}
    for stage, nodes in grouped.items():
        for row, node in enumerate(nodes):
            points[node.node_id] = (stages.get(stage, 0), -row)
    winners = set(tree.stage_winners.values())
    for node in tree.nodes:
        if node.parent_id and node.parent_id in points:
            x, y = points[node.node_id]
            px, py = points[node.parent_id]
            axis.annotate("", xy=(x - 0.12, y), xytext=(px + 0.12, py),
                          arrowprops={"arrowstyle": "->", "color": "#8a9a92", "lw": 1.0})
    for node in tree.nodes:
        x, y = points[node.node_id]
        color = ("#ab462e" if node.status == "buggy" else
                 "#0a756a" if node.node_id in winners else "#4e6791")
        axis.scatter([x], [y], s=160, color=color, zorder=3)
        value = f"{node.primary_metric['value']:.3f}" if node.primary_metric else ("异常" if language == "zh" else "BUG")
        suffix = (" 胜出" if language == "zh" else " WIN") if node.node_id in winners else ""
        axis.text(x + 0.08, y, f"{node.node_id} {node.action}\n{value}{suffix}",
                  va="center", fontsize=8, color="#172920")
    title = "实验搜索树" if language == "zh" else "SEARCH TREE"
    axis.set_title(title, fontsize=15, color="#172920")
    axis.set_xlim(-0.4, max(stages.values(), default=0) + 0.9)
    axis.margins(y=0.08)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _plot_tree_canvas(path, tree):
    row_gap = 95
    canvas = Canvas(1600, max(820, 245 + len(tree.nodes) * row_gap))
    canvas.label(55, 45, "SEARCH TREE", 8)
    for index, title in enumerate(("INITIAL", "BASELINE", "RESEARCH", "ABLATION")):
        canvas.label(80 + index * 390, 130, title, 5)
    stages = {stage["id"]: index for index, stage in enumerate(tree.stages)}
    points = {node.node_id: (95 + 390 * stages[node.stage], 200 + i * row_gap)
              for i, node in enumerate(tree.nodes)}
    ink = b"\x16\x2d\x3d"
    for node in tree.nodes:
        if node.parent_id:
            x, y = points[node.node_id]
            px, py = points[node.parent_id]
            elbow = px - 19
            canvas.rectangle(elbow, py, 20, 3, ink)
            canvas.rectangle(elbow, py, 3, y - py, ink)
            canvas.rectangle(elbow, y, x - elbow + 1, 3, ink)
    winners = set(tree.stage_winners.values())
    for node in tree.nodes:
        x, y = points[node.node_id]
        color = (b"\xab\x46\x2e" if node.status == "buggy" else
                 b"\x0a\x75\x6a" if node.node_id in winners else b"\x4e\x67\x91")
        canvas.rectangle(x - 9, y - 9, 18, 18, color)
        value = f"{node.primary_metric['value']:.3f}" if node.primary_metric else "BUG"
        canvas.label(x + 18, y - 13, f"{node.node_id} {node.action}", 3)
        canvas.label(x + 18, y + 16, value + (" WIN" if node.node_id in winners else ""), 3)
    canvas.save(path)
