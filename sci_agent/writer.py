import hashlib
import json

import matplotlib
import numpy as np

matplotlib.use("Agg")
from matplotlib import pyplot as plt

from .tree import diff, dump


LIMITATION = (
    "The benchmark uses a single synthetic data generator and a single split. "
    "The predefined slices overlap, so their errors cannot be summed. "
    "The candidates change several modeling choices together. Controlled ablations "
    "are needed to attribute the observed gains to individual changes."
)
TEX_ESCAPES = {
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$",
    "&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_",
    "^": r"\textasciicircum{}", "~": r"\textasciitilde{}",
}


class Writer:
    def __init__(self, config, llm, skills, tree):
        self.config = config
        self.llm = llm
        self.skills = skills
        self.tree = tree
        self.root = tree.root

    def write(self, nodes, baseline, champion):
        evidence = self._evidence(nodes, baseline, champion)
        self._figures(nodes, baseline, champion)
        skill = self.skills.load("write", "statistical_reporting", "academic_writing")
        plan = self.llm.complete("write", skill, {"topic": self.config.topic, "evidence": evidence})
        title, sections = self._sections(nodes, baseline, champion, evidence, plan)
        before = self._markdown(title, sections)

        review_skill = self.skills.load("cold_review", "cold_review")
        review = self.llm.complete("cold_review", review_skill,
                                   {"manuscript": before, "evidence": evidence})
        dump(self.root / "cold_review.json", review)
        revision = self.llm.complete("revise", skill, {
            "manuscript": before, "review": review, "evidence": evidence,
            "options": ["limitations", "evaluation", "interpretation"],
        })
        revisions = {
            "evaluation": ("Evaluation protocol", "Test access opened after ranking and hash "
                           "verification. Each frozen finalist was evaluated once."),
            "interpretation": ("Interpretation", "Diagnostic slices support the next experiment. "
                               "The final comparison supports only claims about this benchmark."),
            "limitations": ("Limitations and threats to validity", LIMITATION),
        }
        action = revision.get("revision", review.get("revision"))
        heading, addition = revisions.get(str(action), revisions["limitations"])
        sections = [(heading, [addition]) if name == "Limitations" and heading.startswith("Limitations")
                    else (name, paragraphs) for name, paragraphs in sections]
        if not heading.startswith("Limitations"):
            sections.insert(-1, (heading, [addition]))
        after = self._markdown(title, sections)
        (self.root / "paper.md").write_text(after, encoding="utf-8", newline="\n")
        (self.root / "paper.tex").write_text(self._latex(title, sections), encoding="utf-8")
        dump(self.root / "revision_diff.json", {
            "action": heading,
            "before_sha256": hashlib.sha256(before.encode()).hexdigest(),
            "after_sha256": hashlib.sha256(after.encode()).hexdigest(),
            "diff": diff(before, after, "draft.md", "paper.md"),
        })

    def _evidence(self, nodes, baseline, champion):
        tree = json.loads((self.root / "evolution_tree.json").read_text(encoding="utf-8"))
        rows = []
        for node in nodes:
            row = next(item for item in tree["nodes"] if item["node_id"] == node.node_id)
            evidence = {"generation": row["generation"], "node_id": row["node_id"],
                        "error_slices": row["error_slices"]}
            for split, field in (("diag_dev", "diag_metrics"), ("select_dev", "select_metrics"),
                                 ("test", "test_metrics")):
                if row[field]:
                    path = self.root / "executions" / node.node_id / split / "metrics.json"
                    evidence[split] = json.loads(path.read_text(encoding="utf-8"))
            rows.append(evidence)
        # Bootstrap paired correctness differences on the same held-out examples.
        with np.load(self.root / "dataset/test.npz", allow_pickle=False) as data:
            labels = data["y"]
        baseline_ok, champion_ok = [
            np.load(self.root / "executions" / node.node_id / "test/predictions.npy",
                    allow_pickle=False) == labels for node in (baseline, champion)
        ]
        differences = champion_ok.astype(int) - baseline_ok.astype(int)
        rng = np.random.default_rng(1729)
        means = rng.choice(differences, size=(4000, len(differences)), replace=True).mean(axis=1)
        return {"candidates": rows, "champion": tree["champion"], "paired_test": {
            "accuracy_delta": float(differences.mean()),
            "ci_95": np.quantile(means, [0.025, 0.975]).tolist(),
            "corrected": int((differences == 1).sum()),
            "regressed": int((differences == -1).sum()),
        }}

    def _figures(self, nodes, baseline, champion):
        output = self.root / "figures"
        output.mkdir()
        fig, ax = plt.subplots(figsize=(7.2, 4))
        selected = [node for node in nodes if node.select_metrics]
        ax.plot([n.generation for n in selected], [n.select_metrics["accuracy"] for n in selected],
                color="#175da8", marker="o", label="Selection development")
        finalists = [n for n in nodes if n.test_metrics]
        ax.scatter([n.generation for n in finalists], [n.test_metrics["accuracy"] for n in finalists],
                   color="#b44525", marker="D", label="Held-out finalists", zorder=4)
        ax.set(xlabel="Generation", ylabel="Accuracy", xticks=[n.generation for n in nodes],
               xticklabels=[f"v{n.generation}" for n in nodes])
        ax.legend(frameon=False)
        ax.grid(axis="y", alpha=0.2)
        fig.savefig(output / "evolution_curve.png", dpi=300, bbox_inches="tight")
        plt.close(fig)

        fig, ax = plt.subplots(figsize=(7.2, 4))
        names = [name for name, stat in baseline.error_slices.items() if stat["n"]]
        positions = np.arange(len(names))
        for index, node in enumerate((baseline, champion)):
            bars = ax.bar(positions + (index - 0.5) * 0.35,
                          [node.error_slices[name]["error_rate"] for name in names],
                          width=0.35, color=("#94adcc", "#175da8")[index],
                          label=("Baseline", "Champion")[index])
            ax.bar_label(bars, labels=[f"{bar.get_height():.1%}" for bar in bars], padding=2, fontsize=8)
        ax.set(xticks=positions, xticklabels=[name.replace("_", " ") for name in names],
               ylabel="Diagnostic error rate")
        ax.margins(y=0.23)
        ax.legend(frameon=False)
        fig.savefig(output / "error_slice_recovery.png", dpi=300, bbox_inches="tight")
        plt.close(fig)

    def _sections(self, nodes, baseline, champion, evidence, plan):
        rows = evidence["candidates"]
        base, winner = rows[0], next(row for row in rows if row["node_id"] == champion.node_id)
        pair = evidence["paired_test"]
        low, high = pair["ci_95"]
        test = (f"On {winner['test']['n']} held-out examples, baseline accuracy was "
                f"{base['test']['accuracy']:.2%} and champion accuracy was "
                f"{winner['test']['accuracy']:.2%}. The paired gain was "
                f"{pair['accuracy_delta'] * 100:+.2f} percentage points "
                f"(95% paired bootstrap interval {low * 100:+.2f} to {high * 100:+.2f}).")
        same = baseline is champion
        if same:
            test += " Selection retained the baseline, so the comparison uses the same predictions."
        dev = [
            f"v{row['generation']} ({row['node_id']}) reached diagnostic accuracy "
            f"{row['diag_dev']['accuracy']:.2%} and " +
            (f"selection accuracy {row['select_dev']['accuracy']:.2%}."
             if "select_dev" in row else "no valid selection score.")
            for row in rows
        ]
        slices = []
        for key, first in base["error_slices"].items():
            last = winner["error_slices"][key]
            if first["n"]:
                slices.append(f"{key} had {first['errors']}/{first['n']} errors "
                              f"({first['error_rate']:.2%}) at baseline and "
                              f"{last['errors']}/{last['n']} ({last['error_rate']:.2%}) in the champion.")
        assessment = [
            str(node.diagnosis.get("assessment", {}).get("improvement", "")).strip()
            for node in nodes[1:]
        ]
        # Proposals are attributed and kept separate from authoritative numerical results.
        proposals = ["Proposed intervention: " + item for item in assessment
                     if item and not any(character.isdigit() for character in item)]
        diagnosis = ("Errors on the diagnostic partition were grouped by predefined feature "
                     "bands and true class. Candidate changes were proposed from the ranked "
                     "slice statistics and sampled misclassified rows.")
        selection = ("After candidate generation, selection ranked accuracy on the selection "
                     "partition and broke ties by earliest node ID. The baseline and champion "
                     "hashes were frozen before the held-out comparison.")
        topic = " ".join(self.config.topic.split())
        regressions = pair["regressed"]
        regression_word = "error" if regressions == 1 else "errors"
        sections = [
            ("Abstract", ["We evaluate a diagnose-and-evolve workflow for classification on "
                          "a controlled nonlinear benchmark. " + test]),
            ("Introduction", [f"Research question: {topic}",
                              "The workflow uses individual failures to guide candidate generation "
                              "and reserves a separate partition for selection."]),
            ("Method", [diagnosis, selection] if plan.get("emphasis") == "diagnosis"
                       else [selection, diagnosis]),
            ("Experimental setup", ["The moons benchmark uses a seeded synthetic generator, "
                                    "a curved class boundary and a high-scale nuisance feature. "
                                    "Training, diagnosis, selection and test use disjoint rows."] + proposals),
            ("Results", dev + [test, f"The champion corrected {pair['corrected']} baseline errors "
                                    f"and introduced {regressions} {regression_word}."]),
            ("Error slice analysis", slices),
            ("Limitations", ["Results describe a controlled benchmark under a fixed split."]),
            ("Conclusion", ["The experiment links reproducible model revisions to diagnostic "
                            "evidence and records a held-out comparison after model selection."]),
        ]
        return "Diagnose-and-Evolve Research Agent", sections

    @staticmethod
    def _markdown(title, sections):
        figures = {"Results": "evolution_curve", "Error slice analysis": "error_slice_recovery"}
        lines = [f"# {title}"]
        for name, paragraphs in sections:
            lines.extend([f"## {name}", *paragraphs])
            if name in figures:
                lines.append(f"![{name}](figures/{figures[name]}.png)")
        return "\n\n".join(lines) + "\n"

    @staticmethod
    def _latex(title, sections):
        def escape(text):
            return "".join(TEX_ESCAPES.get(character, character) for character in text)

        figures = {"Results": ("evolution_curve", "Selection accuracy and held-out finalist scores."),
                   "Error slice analysis": ("error_slice_recovery", "Diagnostic error rates by slice.")}
        lines = [r"\documentclass{article}",
                 r"\IfFileExists{iclr2025_conference.sty}{\usepackage{iclr2025_conference}}"
                 r"{\usepackage[margin=1in]{geometry}}",
                 r"\usepackage{graphicx}", r"\usepackage{hyperref}",
                 rf"\title{{{escape(title)}}}", r"\author{Anonymous authors}",
                 r"\begin{document}", r"\maketitle"]
        for name, paragraphs in sections:
            lines.append(r"\begin{abstract}" if name == "Abstract" else rf"\section{{{escape(name)}}}")
            lines.append("\n\n".join(map(escape, paragraphs)))
            if name == "Abstract":
                lines.append(r"\end{abstract}")
            if name in figures:
                path, caption = figures[name]
                lines.extend([r"\begin{figure}[ht]", r"\centering",
                              rf"\includegraphics[width=.86\linewidth]{{figures/{path}.png}}",
                              rf"\caption{{{caption}}}", r"\end{figure}"])
        return "\n".join(lines + [r"\end{document}", ""])
