import hashlib
import re
import shutil
import subprocess
from pathlib import Path

from .context_budget import resolve_language, trim_idea, trim_papers
from .literature import to_bibtex
from .llm import BudgetExceededError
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
SECTION_TITLES_ZH = {
    "Abstract": "摘要",
    "Introduction": "引言",
    "Related Work": "相关工作",
    "Method": "方法",
    "Experiments & Results": "实验与结果",
    "Discussion & Limitations": "讨论与局限性",
    "Conclusion": "结论",
}
CITATION = re.compile(r"\\cite\{([^{}\n]+)\}|\[@([^\]\n]+)\]")
CITE_KEY = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/+-]*")
FIGURE_PATH = re.compile(r"figures/[a-zA-Z0-9][a-zA-Z0-9._-]*\.png")
ICLR_ASSETS = Path(__file__).with_name("assets") / "iclr2025"
TEX_ESCAPES = {
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$",
    "&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_",
    "^": r"\textasciicircum{}", "~": r"\textasciitilde{}",
    "≥": r"$\geq$", "≤": r"$\leq$", "±": r"$\pm$", "×": r"$\times$",
    "÷": r"$\div$", "≈": r"$\approx$", "≠": r"$\neq$", "→": r"$\rightarrow$",
    "←": r"$\leftarrow$", "↔": r"$\leftrightarrow$", "∞": r"$\infty$",
    "—": r"---", "–": r"--",
}


def _paper_figures(figures):
    """Exclude platform-internal search-tree diagnostics from the manuscript."""
    return [f for f in (figures or []) if Path(f).name != "search_tree.png"]


class WriteupAgent:
    def __init__(self, llm, skills, root):
        self.llm = llm
        self.skills = skills
        self.root = Path(root)

    def write(self, idea, papers, tree, results, figures, *, method_spec=None, analysis=None,
              literature_review=None, user_brief=None):
        self.title = " ".join(idea["title"].split())
        self.papers = papers
        self.language = resolve_language(idea.get("topic", self.title), user_brief)
        paper_figures = _paper_figures(figures)
        for figure in paper_figures:
            if not FIGURE_PATH.fullmatch(figure) or not (self.root / figure).is_file():
                raise ValueError(f"Invalid experiment figure: {figure}")
        nodes = {node["node_id"]: node for node in tree["nodes"]}
        best_path = [{key: nodes[node_id][key] for key in
                      ("node_id", "parent_id", "stage", "action", "status", "primary_metric", "rationale")}
                     for node_id in tree["best_path"]]
        self.context = {"idea": trim_idea(idea), "papers": trim_papers(papers), "results": results,
                        "figures": paper_figures, "best_path": best_path,
                        "stage_winners": tree["stage_winners"], "method_spec": method_spec,
                        "analysis": analysis, "literature_review": literature_review,
                        "user_brief": user_brief or {},
                        "language": self.language}
        self.citation_keys = {paper["cite_key"] for paper in papers}
        if any(not CITE_KEY.fullmatch(key) for key in self.citation_keys):
            raise ValueError("Literature contains an invalid BibTeX key")
        skill = self.skills.load("write_section", "iclr_writeup")
        self.sections = {}
        for name in SECTIONS:
            self.sections[name] = self._section("write_section", skill, name,
                                               previous_sections=self.sections.copy())
        (self.root / "references.bib").write_text(to_bibtex(papers), encoding="utf-8")
        return self._export()

    def _section(self, stage, skill, name, **context):
        payload = {**self.context, **context, "section": name}
        papers = getattr(self, "papers", self.context.get("papers", []))
        language = getattr(self, "language", "en")
        payload["papers"] = (
            trim_papers(papers, keep_excerpt=True, excerpt_limit=3000)
            if name in {"Related Work", "Method"} else trim_papers(papers)
        )
        if language == "zh":
            payload["language"] = "zh"
        answer = self.llm.complete(stage, skill, payload)
        try:
            return _validate_prose(answer, name, self.citation_keys)
        except ValueError as exc:
            answer = self.llm.complete(stage, skill + f"\nCorrect the section: {exc}", payload)
            return _validate_prose(answer, name, self.citation_keys)

    def _install_latex_assets(self):
        for asset in ("iclr2025_conference.sty", "iclr2025_conference.bst",
                      "fancyhdr.sty", "natbib.sty"):
            source = ICLR_ASSETS / asset
            if source.is_file():
                shutil.copyfile(source, self.root / asset)

    def _export(self):
        self._install_latex_assets()
        papers = getattr(self, "papers", self.context.get("papers", []))
        language = getattr(self, "language", "en")
        results, figures = (self.context[key] for key in ("results", "figures"))
        manuscript = _markdown(self.title, self.sections, papers, results, figures,
                               language=language)
        (self.root / "paper.md").write_text(manuscript, encoding="utf-8", newline="\n")
        (self.root / "paper.tex").write_text(
            _latex(self.title, self.sections, results, figures, language=language),
            encoding="utf-8", newline="\n")
        return manuscript

    def refine(self, manuscript, weaknesses, *, round_number=1):
        before = self.sections.copy()
        skill = self.skills.load("revise_section", "iclr_writeup")
        for name in SECTIONS:
            findings = [item for item in weaknesses if item["section"] == name]
            if findings:
                self.sections[name] = self._section("revise_section", skill, name,
                                                    text=before[name], findings=findings)
        revised = self._export()
        changed = [name for name in SECTIONS if before[name] != self.sections[name]]
        review = self.root / "review"
        review.mkdir(parents=True, exist_ok=True)
        suffix = "" if round_number == 1 else f"_v{round_number}"
        draft_name = f"draft{suffix}.md"
        (review / draft_name).write_text(manuscript, encoding="utf-8", newline="\n")
        dump(review / f"revision_diff{suffix}.json", {
            "before_sha256": hashlib.sha256(manuscript.encode("utf-8")).hexdigest(),
            "after_sha256": hashlib.sha256(revised.encode("utf-8")).hexdigest(),
            "changed_sections": changed, "diff": diff(manuscript, revised, f"review/{draft_name}", "paper.md"),
            "section_diffs": {name: diff(before[name], self.sections[name], "draft", "revision")
                              for name in changed},
        })
        return revised

    def compile(self, enabled, timeout):
        status = {"status": "disabled", "repairs": 0}
        if enabled:
            self._install_latex_assets()
            source = self.root / "paper.tex"
            text = source.read_text(encoding="utf-8") if source.is_file() else ""
            has_cjk = bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", text))
            xelatex, pdflatex = shutil.which("xelatex"), shutil.which("pdflatex")
            bibtex = shutil.which("bibtex")
            engine = xelatex if has_cjk and xelatex else pdflatex
            if engine and bibtex:
                status = self._compile(engine, bibtex, timeout)
            else:
                missing = []
                if not engine:
                    missing.append("xelatex/pdflatex" if has_cjk else "pdflatex")
                if not bibtex:
                    missing.append("bibtex")
                status.update(status="tool_unavailable", missing=missing)
        dump(self.root / "pdf_status.json", status)
        return status

    def _compile(self, engine, bibtex, timeout):
        source = self.root / "paper.tex"
        pdf = self.root / "paper.pdf"
        original = source.read_text(encoding="utf-8")
        log_path = self.root / "latex_compile.log"
        status = {"status": "failed", "repairs": 0, "log": log_path.name}
        command = [engine, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", source.name]
        with log_path.open("w", encoding="utf-8") as log:
            for attempt in range(3):
                pdf.unlink(missing_ok=True)
                log.write(f"Attempt {attempt + 1}\n")
                for args in (command, [bibtex, "paper"], command, command):
                    try:
                        proc = subprocess.run(args, cwd=self.root, capture_output=True, timeout=timeout)
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        errors = str(exc)
                        log.write(errors + "\n")
                        break
                    errors = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")
                    log.write(errors)
                    if proc.returncode:
                        break
                else:
                    if pdf.is_file():
                        return {**status, "status": "compiled"}
                if attempt < 2:
                    skill = self.skills.load("repair_latex", "iclr_writeup")
                    status["repairs"] += 1
                    try:
                        answer = self.llm.complete("repair_latex", skill, {
                            "latex": source.read_text(encoding="utf-8"), "errors": errors[-12000:],
                        })
                    except BudgetExceededError:
                        raise
                    except (ValueError, RuntimeError, OSError) as exc:
                        log.write(f"Repair request failed: {exc}\n")
                        break
                    repair = answer.get("latex")
                    if isinstance(repair, str) and repair.strip():
                        source.write_text(repair, encoding="utf-8")
        pdf.unlink(missing_ok=True)
        source.write_text(original, encoding="utf-8")
        return status



def _validate_prose(response, section, citation_keys):
    if not isinstance(response, dict):
        raise ValueError(f"{section} must be returned as a JSON object")
    text = None
    for key in ("text", "revised_text", "content", "section_text"):
        candidate = response.get(key)
        if isinstance(candidate, str) and candidate.strip():
            text = candidate
            break
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{section} requires nonempty text")

    def format_citation(match):
        keys = [key.strip().lstrip("@")
                for key in re.split(r"[,;，；]", match[1] or match[2])]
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


def _experiment_tables(results, language="en"):
    if language == "zh":
        return (
            ("main", "主对比实验", results["main_table"]),
            ("ablations", "消融实验", results["ablation_table"]),
        )
    return (
        ("main", "Main comparison", results["main_table"]),
        ("ablations", "Ablation study", results["ablation_table"]),
    )


def _format_cell(value):
    if value is None:
        return "—"
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if abs(value) >= 100 and value.is_integer():
            return str(int(value))
        return f"{value:.4f}"
    return str(value)


def _table_rows(rows):
    columns = list(dict.fromkeys(key for row in rows for key in row))
    cells = [[_format_cell(row.get(column)) for column in columns] for row in rows]
    return columns, cells


def _figure_caption(figure, language="en"):
    stem = Path(figure).stem.lower()
    if language == "zh":
        zh_map = {
            "comparison": "主对比实验结果",
            "ablation": "消融实验结果",
            "learning_curve": "学习曲线与收敛过程",
            "sensitivity": "超参数敏感性分析",
        }
        for key, label in zh_map.items():
            if key in stem:
                return label
    return Path(figure).stem.replace("_", " ").replace("-", " ").capitalize()


def _primary_metric(results, language="en"):
    primary = results["primary_metric"]
    val = _format_cell(primary["value"])
    if language == "zh":
        preferred = {"min": "越低越好", "max": "越高越好"}[primary["direction"]]
        return f"所选实验报告的主指标 {primary['name']} = {val}（{preferred}）。"
    preferred = {"min": "lower", "max": "higher"}[primary["direction"]]
    return f"The selected experiment reports {primary['name']} = {val} ({preferred} is better)."


def _markdown(title, sections, papers, results, figures, language="en"):
    chinese = language == "zh"
    figures = _paper_figures(figures)
    lines = [f"# {title}"]
    for name, text in sections.items():
        heading = SECTION_TITLES_ZH.get(name, name) if chinese else name
        lines.extend([f"## {heading}", text])
        if name == "Experiments & Results":
            if chinese:
                lines.append(_primary_metric(results, "zh"))
                lines.append("表 1 汇总了主对比实验结果，表 2 报告了消融实验结果。")
            else:
                lines.append(_primary_metric(results))
                lines.append("Table 1 summarizes the baseline comparisons. Table 2 reports the ablations.")
            for index, (_, caption, rows) in enumerate(_experiment_tables(results, language), start=1):
                label = "表" if chinese else "Table"
                lines.extend([f"**{label} {index}. {caption}.**", _markdown_table(rows)])
            if figures:
                if chinese:
                    references = "、".join(f"图 {number}" for number in range(1, len(figures) + 1))
                    lines.append(f"实验结果图见 {references}。")
                else:
                    references = ", ".join(f"Figure {number}" for number in range(1, len(figures) + 1))
                    lines.append(f"The experiment plots are shown in {references}.")
            for index, path in enumerate(figures, start=1):
                if chinese:
                    lines.append(f"![图 {index}. {_figure_caption(path, language)}]({path})")
                else:
                    lines.append(f"![Figure {index}. {_figure_caption(path, language)}.]({path})")

    used = {key for text in sections.values() for match in CITATION.finditer(text)
            for key in (match[1] or match[2] or "").split(",") if key.strip()}
    if used:
        lines.append("## 参考文献" if chinese else "## References")
        for paper in papers:
            if paper["cite_key"] in used:
                authors = ("、".join(paper["authors"])) if chinese else (", ".join(paper["authors"]))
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


_LATEX_LITERAL = CITATION.pattern + r"|(?<!\\)(?:\$\$[^$]+\$\$|\$[^$\n]+\$)"
_INLINE_CODE = r"(?<![\\`])`[^`\n]+`(?!`)"
_INLINE_BODY = rf"(?:{_LATEX_LITERAL}|{_INLINE_CODE}|[^*$`\n])+?"
_LATEX_MARKUP = re.compile(
    rf"(?P<literal>{_LATEX_LITERAL})|(?P<code>{_INLINE_CODE})"
    rf"|(?<![\\*])\*\*(?!\s)(?P<bold>{_INLINE_BODY})(?<!\s)\*\*(?!\*)"
    rf"|(?<![\w\\*])\*(?!\s)(?P<emphasis>{_INLINE_BODY})(?<!\s)\*(?![\w*])"
)


def _latex_prose(text):
    fragments = []
    end = 0
    for match in _LATEX_MARKUP.finditer(text):
        plain = _tex(text[end:match.start()])
        fragments.append(re.sub(r"\n+", "\n\n", plain))
        if match["literal"]:
            value = match[0]
            fragments.append(r"\[" + value[2:-2] + r"\]" if value.startswith("$$") else value)
        elif match["code"] is not None:
            fragments.append(r"\texttt{" + _tex(match["code"][1:-1]) + "}")
        else:
            value = match["bold"] or match["emphasis"]
            command = r"\textbf{" if match["bold"] else r"\emph{"
            fragments.append(command + _latex_prose(value) + "}")
        end = match.end()
    tail = _tex(text[end:])
    fragments.append(re.sub(r"\n+", "\n\n", tail))
    return "".join(fragments).strip()


def _latex_table(label, caption, rows, language="en"):
    columns, cells = _table_rows(rows)
    alignment = ">{\\raggedright\\arraybackslash}X" * len(columns)
    content = [" & ".join(map(_tex, row)) + r" \\" for row in [columns, *cells]]
    suffix = "" if language == "zh" else "."
    return [r"\begin{table}[!htbp]", r"\centering", r"\small",
            rf"\caption{{{_tex(caption)}{suffix}}}\label{{tab:{label}}}",
            rf"\begin{{tabularx}}{{\textwidth}}{{@{{}}{alignment}@{{}}}}",
            r"\toprule", content[0], r"\midrule", *content[1:], r"\bottomrule",
            r"\end{tabularx}", r"\end{table}"]


def _latex(title, sections, results, figures, *, bibliography="references", figure_prefix="",
           language="en"):
    chinese = language == "zh"
    figures = _paper_figures(figures)
    lines = [r"\documentclass{article}"]
    document_text = title + "\n".join(sections.values()) + str(results)
    has_cjk = bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", document_text))
    if chinese:
        lines.extend([
            r"\usepackage[UTF8,scheme=plain]{ctex}",
            r"\usepackage{iclr2025_conference}",
            r"\iclrfinalcopy",
            r"\lhead{}",
            r"\usepackage{amsmath,amssymb,graphicx,tabularx,booktabs,natbib,hyperref,placeins}",
            r"\renewcommand{\abstractname}{摘要}",
            r"\renewcommand{\refname}{参考文献}",
            r"\linespread{1.18}\selectfont",
            r"\setlength{\parskip}{0.45em}",
        ])
    else:
        lines.append(r"\usepackage{iclr2025_conference}")
        lines.append(r"\iclrfinalcopy")
        lines.append(r"\lhead{}")
        if has_cjk:
            lines.append(r"\usepackage[UTF8,scheme=plain]{ctex}")
        lines.append(r"\usepackage{amsmath,amssymb,graphicx,tabularx,booktabs,placeins}")
        lines.append(r"\setlength{\parskip}{0.35em}")
    author = "匿名作者" if chinese else "Anonymous authors"
    lines.extend([rf"\title{{{_tex(title)}}}", rf"\author{{{author}}}",
                  r"\begin{document}", r"\maketitle"])
    for name, text in sections.items():
        section_title = SECTION_TITLES_ZH.get(name, name) if chinese else name
        if name == "Abstract":
            lines.extend([r"\begin{abstract}", _latex_prose(text), r"\end{abstract}"])
            continue
        lines.extend([rf"\section{{{_tex(section_title)}}}", _latex_prose(text), ""])
        if name == "Experiments & Results":
            if chinese:
                lines.extend([
                    _tex(_primary_metric(results, "zh")),
                    "",
                    r"表~\ref{tab:main} 汇总了主对比实验结果，表~\ref{tab:ablations} 报告了消融实验结果。",
                ])
            else:
                lines.extend([_tex(_primary_metric(results)),
                              "",
                              r"Table~\ref{tab:main} summarizes the baseline comparisons. "
                              r"Table~\ref{tab:ablations} reports the ablations."])
            for label, caption, rows in _experiment_tables(results, language):
                lines.extend(_latex_table(label, caption, rows, language=language))
            if figures:
                if chinese:
                    references = "、".join(rf"图~\ref{{fig:experiment-{n}}}"
                                           for n in range(1, len(figures) + 1))
                    lines.append(f"实验结果图见 {references}。")
                else:
                    references = ", ".join(rf"Figure~\ref{{fig:experiment-{n}}}"
                                           for n in range(1, len(figures) + 1))
                    lines.append(f"The experiment plots are shown in {references}.")
            suffix = "" if chinese else "."
            for index, path in enumerate(figures, start=1):
                lines.extend([r"\begin{figure}[!htbp]", r"\centering",
                              rf"\includegraphics[width=0.92\linewidth]{{{figure_prefix}{path}}}",
                              rf"\caption{{{_tex(_figure_caption(path, language))}{suffix}}}"
                              rf"\label{{fig:experiment-{index}}}", r"\end{figure}"])
            lines.append(r"\FloatBarrier")
    lines.extend([r"\bibliographystyle{iclr2025_conference}", rf"\bibliography{{{bibliography}}}",
                  r"\end{document}", ""])
    return "\n".join(lines)
