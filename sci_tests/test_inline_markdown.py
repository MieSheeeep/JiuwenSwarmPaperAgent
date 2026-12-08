from sci_agent.writeup import _latex_prose


def test_inline_markdown_preserves_latex():
    text = r"**bold** *emphasis* `a_b` $x * y$ \cite{key} $$x * y$$ 2 * 3 * 4"
    assert _latex_prose(text) == (
        r"\textbf{bold} \emph{emphasis} \texttt{a\_b} $x * y$ \cite{key} \[x * y\] 2 * 3 * 4"
    )


def test_formatted_prose_can_contain_math_and_citations():
    assert _latex_prose(r"**Use $x * y$ from \cite{key}** and `$x_y$`.") == (
        r"\textbf{Use $x * y$ from \cite{key}} and \texttt{\$x\_y\$}."
    )
