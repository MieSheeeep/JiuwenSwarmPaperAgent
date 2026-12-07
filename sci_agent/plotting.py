"""Render the recorded experiment graph as a print-resolution PNG."""

from .offline_experiment import Canvas


def plot_tree(path, tree):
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
