"""Reproducible proxy benchmark used by the offline rehearsal backend."""

import hashlib
import json
import random
import re
import statistics
import struct
import zlib
from pathlib import Path


TOPIC = 'Adaptive Context Compression for Long-Horizon LLM Agents'
STAGE = 'ablation_and_plotting'
WEIGHTS = (0.8, 0.06)
BASELINE_WEIGHT = 0.2
TRIALS = 600


def benchmark(topic):
    """Generate new ranking instances conditioned on topic and observation quality."""
    topic_hash = hashlib.sha256(topic.encode("utf-8")).hexdigest()
    concepts = list(dict.fromkeys(re.findall(r"[^\W_]+", topic.casefold()))) or [topic]
    budget = min(8, max(3, len(concepts)))
    rng = random.Random(int(topic_hash[:16], 16))
    cases = []
    for index in range(TRIALS):
        noisy = index % 2 == 0
        query_topic = concepts[(index // 2) % len(concepts)]
        candidates = []
        for j in range(6 * budget):
            candidate_topic = rng.choice(concepts)
            latent = rng.gauss(0, 1) + 0.75 * (candidate_topic == query_topic)
            signal = latent + rng.gauss(0, 0.8)
            auxiliary = latent + rng.gauss(0, 2.8 if noisy else 0.4)
            candidates.append((j, latent, signal, auxiliary))
        targets = sorted(candidates, key=lambda row: row[1], reverse=True)[:budget]
        cases.append((noisy, candidates, {target[0] for target in targets}))
    return cases, budget, concepts, topic_hash


def recall(cases, budget, weight):
    def rank(candidates, noisy):
        if weight is None:
            return candidates[:budget]
        mix = weight(noisy)
        return sorted(candidates, key=lambda row: (1 - mix) * row[2] + mix * row[3],
                      reverse=True)[:budget]

    scores = [
        (noisy, len({row[0] for row in rank(candidates, noisy)} & targets) / budget)
        for noisy, candidates, targets in cases
    ]
    values = [score for _, score in scores]
    return {
        "Recall": round(statistics.mean(values), 6),
        "SE": round(statistics.stdev(values) / len(values) ** 0.5, 6),
        "Noisy": round(statistics.mean(score for noisy, score in scores if noisy), 6),
        "Clean": round(statistics.mean(score for noisy, score in scores if not noisy), 6),
    }


# Five-by-seven glyphs for the fixed chart labels in the stdlib renderer.
_GLYPHS = {
    "H": "1111111f111111", "J": "0702020202120c", "K": "11121418141211",
    "W": "11111115151b11", "V": "11111111110a04", "Y": "11110a04040404", "Z": "1f01020408101f",
    "-": "0000001f000000", "F": "1f10101e101010",
    "A": "0e11111f111111", "B": "1e11111e11111e", "C": "0f10101010100f",
    "D": "1e11111111111e", "E": "1f10101e10101f",
    "G": "0f10101711110f", "I": "1f04040404041f", "L": "1010101010101f",
    "M": "111b1515111111", "N": "11191915131311", "O": "0e11111111110e",
    "P": "1e11111e101010", "R": "1e11111e141211", "S": "0f10100e01011e",
    "T": "1f040404040404", "U": "1111111111110e", "X": "11110a040a1111",
    "0": "0e11131519110e", "1": "040c040404040e", "2": "0e11010204081f",
    "3": "1f01020601011e", "4": "02060a121f0202", "5": "1f101e0101011e",
    "6": "0608101e11110e", "7": "1f010204080808", "8": "0e11110e11110e",
    "9": "0e11110f01020c", ".": "00000000000c0c",
}


class Canvas:
    def __init__(self, width, height):
        self.width, self.height = width, height
        self.pixels = [bytearray(b"\xf4\xf7\xf9" * width) for _ in range(height)]

    def rectangle(self, x, y, width, height, color):
        for line in self.pixels[y:y + height]:
            line[x * 3:(x + width) * 3] = color * width

    def label(self, x, y, text, scale):
        for index, character in enumerate(text.upper()):
            glyph = bytes.fromhex(_GLYPHS.get(character, "00000000000000"))
            for dy, mask in enumerate(glyph):
                for dx in range(5):
                    if mask & (16 >> dx):
                        self.rectangle(x + (6 * index + dx) * scale, y + dy * scale,
                                       scale, scale, b"\x16\x2d\x3d")

    def save(self, path):
        def chunk(name, data):
            return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

        path.write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">2I5B", self.width, self.height, 8, 2, 0, 0, 0))
            + chunk(b"pHYs", struct.pack(">IIB", 11811, 11811, 1))
            + chunk(b"IDAT", zlib.compress(b"".join(b"\x00" + row for row in self.pixels)))
            + chunk(b"IEND", b"")
        )


def stdlib_plot(path, title, rows):
    chart = Canvas(1440, 720)
    chart.label(72, 51, title, 8)
    left, span = 340, 945
    for tick in range(6):
        x = left + span * tick // 5
        chart.rectangle(x, 160, 2, 431, b"\xcb\xd5\xe1")
        chart.label(x - 16, 624, f"{tick / 5:.1f}", 4)
    for index, row in enumerate(rows):
        y = 185 + index * 100
        score = row["Recall"]
        chart.label(72, y + 12, row["Method"], 4)
        chart.rectangle(left, y, round(span * score), 55,
                        b"\x0a\x75\x6a" if row["Method"] == "Proposed" else b"\x4e\x67\x91")
        lower, upper = [left + round(span * bound) for bound in (score - row["SE"], score + row["SE"])]
        ink = b"\x16\x2d\x3d"
        chart.rectangle(lower, y + 26, upper - lower + 1, 3, ink)
        for x in (lower, upper):
            chart.rectangle(x, y + 19, 3, 17, ink)
        chart.label(max(upper + 12, left + round(span * score) + 12), y + 18, f"{score:.3f}", 4)
    chart.label(left, 667, "RECALL", 4)
    chart.save(path)


def plot(path, title, rows):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        stdlib_plot(path, title, rows)
        return

    fig, axis = plt.subplots(figsize=(7.2, 3.4), layout="constrained")
    axis.barh([row["Method"] for row in rows], [row["Recall"] for row in rows],
              xerr=[row["SE"] for row in rows], capsize=4,
              color=["#0a756a" if row["Method"] == "Proposed" else "#4e6791" for row in rows])
    axis.invert_yaxis()
    axis.set(xlim=(0, 1), xlabel="Mean top-k recall (±1 SE)", title=title)
    axis.grid(axis="x", alpha=0.2)
    fig.savefig(path, dpi=300)
    plt.close(fig)


def main():
    cases, budget, concepts, topic_hash = benchmark(TOPIC)

    def main_weight(noisy):
        return WEIGHTS[int(noisy)]

    def fixed(noisy):
        return BASELINE_WEIGHT

    def row(name, weight):
        return {"Method": name, **recall(cases, budget, weight)}

    proposed = row("Proposed", main_weight)
    main_rows = [row("Uniform", None), row("Signal", lambda noisy: 0.0),
                 row("Tuned", fixed), proposed]
    ablations = [proposed, row("No aux", lambda noisy: 0.0), row("No gate", fixed)]
    results = {
        "topic": TOPIC,
        "protocol": {
            "kind": "synthetic proxy", "trials": TRIALS, "budget": budget,
            "candidates_per_trial": 6 * budget, "stage": STAGE, "query_concepts": concepts,
            "baseline_weight": BASELINE_WEIGHT,
            "proposed_auxiliary_weight_clean": main_weight(False),
            "proposed_auxiliary_weight_noisy": main_weight(True),
            "scope": "Paired exploratory benchmark reused for iteration and selection.",
        },
        "main_table": main_rows,
        "ablation_table": ablations,
        "failure_analysis": {
            "noisy_recall": proposed["Noisy"], "clean_recall": proposed["Clean"],
            "clean_minus_noisy": round(proposed["Clean"] - proposed["Noisy"], 6),
            "caveat": "Quality strata are observable by construction in the simulation.",
        },
        "primary_metric": {"name": "mean top-k recall", "direction": "max", "value": proposed["Recall"],
                           "benchmark": f"paired-ranking-{topic_hash[:12]}"},
    }
    Path("results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    if STAGE != "ablation_and_plotting":
        return
    figures = Path("figures")
    figures.mkdir(exist_ok=True)
    plot(figures / "comparison.png", "Main comparison", main_rows)
    plot(figures / "ablation.png", "Ablation", ablations)


if __name__ == "__main__":
    main()
