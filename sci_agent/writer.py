import hashlib
import re
from pathlib import Path

from .tree import diff, dump


SECTIONS = (
    "Abstract",
    "Introduction",
    "Related Work",
    "Method",
    "Experiments & Results",
    "Discussion & Limitations",
    "Conclusion",
)
SCORE_DIMENSIONS = ("Novelty", "Soundness", "Experimental Rigor", "Clarity")
CITATION = re.compile(r"\\cite\{([^{}\n]+)\}|\[@([^\]\n]+)\]")
CITE_KEY = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/+-]*")
FIGURE_PATH = re.compile(r"figures/[a-zA-Z0-9][a-zA-Z0-9._-]*\.png")
TEX_ESCAPES = {
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$",
    "&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_",
    "^": r"\textasciicircum{}", "~": r"\textasciitilde{}",
}


class Writer:
    def __init__(self, llm, skills, root):
        self.llm = llm
        self.skills = skills
        self.root = Path(root)

    def write(self, proposal, papers, results, figures):
        title = " ".join(proposal["title"].split())
        for figure in figures:
            path = self.root / figure
            if not FIGURE_PATH.fullmatch(figure) or not path.is_file():
                raise ValueError(f"Invalid experiment figure: {figure}")
        context = {"proposal": proposal, "papers": papers, "results": results, "figures": figures}
        citation_keys = {paper["cite_key"] for paper in papers}
        if any(not CITE_KEY.fullmatch(key) for key in citation_keys):
            raise ValueError("Literature contains an invalid BibTeX key")
        writing_skill = self.skills.load("write_section", "academic_writing")
        sections = {}
        for name in SECTIONS:
            payload = {**context, "section": name, "previous_sections": sections.copy()}
            sections[name] = self._section_text("write_section", writing_skill, payload, citation_keys)

        initial_sections = sections.copy()
        before = _markdown(title, initial_sections, papers, results, figures)
        review_dir = self.root / "review"
        review_dir.mkdir(parents=True, exist_ok=True)
        (review_dir / "draft.md").write_text(before, encoding="utf-8", newline="\n")
        (review_dir / "draft.tex").write_text(
            _latex(title, initial_sections, results, figures, bibliography="../references",
                   figure_prefix="../"),
            encoding="utf-8", newline="\n")

        review_skill = self.skills.load("cold_review", "cold_review")
        review = _validate_review(self.llm.complete(
            "cold_review", review_skill, {"paper": before, "papers": papers, "results": results}))
        dump(review_dir / "cold_review.json", review)

        if review["findings"]:
            revision_skill = self.skills.load("revise_section", "academic_writing")
            for name in SECTIONS:
                findings = [finding for finding in review["findings"] if finding["section"] == name]
                if findings:
                    payload = {**context, "section": name, "text": sections[name], "findings": findings}
                    sections[name] = self._section_text("revise_section", revision_skill,
                                                        payload, citation_keys)

        after = _markdown(title, sections, papers, results, figures)
        (self.root / "paper.md").write_text(after, encoding="utf-8", newline="\n")
        (self.root / "paper.tex").write_text(
            _latex(title, sections, results, figures), encoding="utf-8", newline="\n")
        changed = [name for name in SECTIONS if sections[name] != initial_sections[name]]
        dump(review_dir / "revision_diff.json", {
            "before_sha256": hashlib.sha256(before.encode("utf-8")).hexdigest(),
            "after_sha256": hashlib.sha256(after.encode("utf-8")).hexdigest(),
            "changed_sections": changed,
            "diff": diff(before, after, "review/draft.md", "paper.md"),
            "section_diffs": {
                name: diff(initial_sections[name], sections[name], "draft", "revision")
                for name in changed
            },
        })

    def _section_text(self, stage, skill, payload, citation_keys):
        response = self.llm.complete(stage, skill, payload)
        try:
            return _validate_prose(response, payload["section"], citation_keys)
        except ValueError as exc:
            correction = f"\nCorrect this issue in your response: {exc}"
        return _validate_prose(self.llm.complete(stage, skill + correction, payload),
                               payload["section"], citation_keys)


def _validate_prose(response, section, citation_keys):
    if not isinstance(response, dict):
        raise ValueError(f"{section} must be returned as a JSON object")
    text = response.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{section} requires nonempty text")

    def format_citation(match):
        keys = [key.strip().lstrip("@") for key in re.split(r"[,;]", match[1] or match[2])]
        unknown = set(keys) - citation_keys
        if unknown:
            raise ValueError("Unknown citation keys: " + ", ".join(sorted(unknown)))
        return r"\cite{" + ",".join(keys) + "}"

    remainder = CITATION.sub("", text)
    if re.search(r"\\cite\w*\b|\[@", remainder):
        raise ValueError("Use the exact citation form \\cite{cite_key}")
    normalized = CITATION.sub(format_citation, text.strip())
    if section == "Related Work" and citation_keys and not CITATION.search(normalized):
        raise ValueError("Related Work requires at least one supplied citation")
    return normalized


def _validate_review(review):
    if not isinstance(review, dict) or not isinstance(review.get("scores"), dict):
        raise ValueError("Cold review requires four scores")
    scores = review["scores"]
    for dimension in SCORE_DIMENSIONS:
        value = scores.get(dimension)
        if type(value) not in (int, float) or not 1 <= value <= 10:
            raise ValueError(f"Cold review requires a 1–10 score for {dimension}")
    findings = review.get("findings")
    if not isinstance(findings, list):
        raise ValueError("Cold review findings must be a list")
    for finding in findings:
        if (not isinstance(finding, dict) or finding.get("section") not in SECTIONS
                or any(not isinstance(finding.get(key), str) or not finding[key].strip()
                       for key in ("issue", "recommendation"))):
            raise ValueError("Each cold review finding requires a section, issue and recommendation")
    return review


def _experiment_tables(results):
    return (
        ("main", "Main comparison", results["main_table"]),
        ("ablations", "Ablation study", results["ablation_table"]),
    )


def _table_rows(rows):
    columns = list(dict.fromkeys(key for row in rows for key in row))
    cells = [[str(row[column]) if row.get(column) is not None else "—" for column in columns]
             for row in rows]
    return columns, cells


def _figure_caption(figure):
    return Path(figure).stem.replace("_", " ").replace("-", " ").capitalize()


def _primary_metric(results):
    primary = results["primary_metric"]
    preferred = {"min": "lower", "max": "higher"}[primary["direction"]]
    return f"The selected experiment reports {primary['name']} = {primary['value']} ({preferred} is better)."


def _markdown(title, sections, papers, results, figures):
    lines = [f"# {title}"]
    for name, text in sections.items():
        lines.extend([f"## {name}", text])
        if name == "Experiments & Results":
            lines.append(_primary_metric(results))
            lines.append("Table 1 summarizes the baseline comparisons. Table 2 reports the ablations.")
            for index, (_, caption, rows) in enumerate(_experiment_tables(results), start=1):
                lines.extend([f"**Table {index}. {caption}.**", _markdown_table(rows)])
            if figures:
                references = ", ".join(f"Figure {number}" for number in range(1, len(figures) + 1))
                lines.append(f"The experiment plots are shown in {references}.")
            for index, path in enumerate(figures, start=1):
                lines.append(f"![Figure {index}. {_figure_caption(path)}.]({path})")

    used = {key for text in sections.values() for match in CITATION.finditer(text)
            for key in match[1].split(",")}
    if used:
        lines.append("## References")
        for paper in papers:
            if paper["cite_key"] in used:
                authors = ", ".join(paper["authors"])
                lines.append(f"[{paper['cite_key']}] {authors} ({paper['year']}). "
                             f"{paper['title']}. {paper['url']}")
    return "\n\n".join(lines) + "\n"


def _markdown_table(rows):
    def line(cells):
        escaped = [cell.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")
                   for cell in cells]
        return "| " + " | ".join(escaped) + " |"

    columns, cells = _table_rows(rows)
    return "\n".join([line(columns), line(["---"] * len(columns)), *map(line, cells)])


def _tex(text):
    return "".join(TEX_ESCAPES.get(character, character) for character in text)


def _latex_prose(text):
    fragments = []
    end = 0
    for match in CITATION.finditer(text):
        fragments.extend([_tex(text[end:match.start()]), match[0]])
        end = match.end()
    fragments.append(_tex(text[end:]))
    return "".join(fragments)


def _latex_table(label, caption, rows):
    columns, cells = _table_rows(rows)
    alignment = ">{\\raggedright\\arraybackslash}X" * len(columns)
    content = [" & ".join(map(_tex, row)) + r" \\" for row in [columns, *cells]]
    return [r"\begin{table*}[t]", r"\centering", r"\small",
            rf"\caption{{{_tex(caption)}.}}\label{{tab:{label}}}",
            rf"\begin{{tabularx}}{{\textwidth}}{{@{{}}{alignment}@{{}}}}",
            r"\toprule", content[0], r"\midrule", *content[1:], r"\bottomrule",
            r"\end{tabularx}", r"\end{table*}"]


def _latex(title, sections, results, figures, *, bibliography="references", figure_prefix=""):
    lines = [r"\documentclass[10pt,twocolumn]{article}", r"\usepackage[margin=.8in]{geometry}",
             r"\usepackage{iftex}",
             r"\ifPDFTeX\usepackage[T1]{fontenc}\else\usepackage{fontspec}\fi"]
    document_text = title + "\n".join(sections.values()) + str(results)
    if re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", document_text):
        lines.append(r"\usepackage[UTF8,scheme=plain]{ctex}")
    lines.extend([r"\usepackage{graphicx,tabularx,booktabs}",
                  r"\usepackage[numbers,sort&compress]{natbib}", r"\usepackage[hidelinks]{hyperref}",
                  rf"\title{{{_tex(title)}}}", r"\author{Anonymous authors}",
                  r"\begin{document}", r"\maketitle"])
    for name, text in sections.items():
        if name == "Abstract":
            lines.extend([r"\begin{abstract}", _latex_prose(text), r"\end{abstract}"])
            continue
        lines.extend([rf"\section{{{_tex(name)}}}", _latex_prose(text), ""])
        if name == "Experiments & Results":
            lines.extend([_tex(_primary_metric(results)),
                          r"Table~\ref{tab:main} summarizes the baseline comparisons. "
                          r"Table~\ref{tab:ablations} reports the ablations."])
            for label, caption, rows in _experiment_tables(results):
                lines.extend(_latex_table(label, caption, rows))
            if figures:
                references = ", ".join(rf"Figure~\ref{{fig:experiment-{n}}}"
                                       for n in range(1, len(figures) + 1))
                lines.append(f"The experiment plots are shown in {references}.")
            for index, path in enumerate(figures, start=1):
                lines.extend([r"\begin{figure}[tbp]", r"\centering",
                              rf"\includegraphics[width=\linewidth]{{{figure_prefix}{path}}}",
                              rf"\caption{{{_tex(_figure_caption(path))}.}}"
                              rf"\label{{fig:experiment-{index}}}", r"\end{figure}"])
    lines.extend([r"\bibliographystyle{plainnat}", rf"\bibliography{{{bibliography}}}",
                  r"\end{document}", ""])
    return "\n".join(lines)
