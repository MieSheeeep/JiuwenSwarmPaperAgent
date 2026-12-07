import subprocess

from sci_agent import writeup
from sci_agent.skills import Skills
from sci_agent.writeup import WriteupAgent


def test_compiler_passes_error_to_repair_and_builds_pdf(monkeypatch, tmp_path):
    calls = []
    source = tmp_path / "paper.tex"
    source.write_text("broken", encoding="utf-8")

    class Model:
        def complete(self, stage, skill, payload):
            assert stage == "repair_latex"
            assert payload == {"latex": "broken", "errors": "! Undefined control sequence"}
            return {"latex": "fixed"}

    def run(args, *, cwd, capture_output, timeout):
        calls.append(args[0])
        assert cwd == tmp_path and timeout == 5 and capture_output
        if source.read_text(encoding="utf-8") == "broken":
            return subprocess.CompletedProcess(args, 1, b"! Undefined control sequence", b"")
        if args[0] == "pdflatex":
            (cwd / "paper.pdf").write_bytes(b"%PDF-1.7")
        return subprocess.CompletedProcess(args, 0, b"ok\n", b"")

    monkeypatch.setattr(writeup.shutil, "which", lambda name: name)
    monkeypatch.setattr(writeup.subprocess, "run", run)
    agent = WriteupAgent(Model(), Skills(tmp_path), tmp_path)
    assert agent.compile(True, 5)["status"] == "compiled"
    assert calls == ["pdflatex", "pdflatex", "bibtex", "pdflatex", "pdflatex"]
    assert source.read_text(encoding="utf-8") == "fixed"
    assert (tmp_path / "paper.pdf").is_file()
