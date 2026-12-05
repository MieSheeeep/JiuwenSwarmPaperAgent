import json
from pathlib import Path


class Skills:
    def __init__(self, run_dir):
        self.root = Path(__file__).resolve().parent.parent / "sci_skills"
        self.trace = run_dir / "skill_loads.jsonl"

    def load(self, stage, *names):
        sections = []
        for name in names:
            sections.append((self.root / f"{name}.md").read_text(encoding="utf-8"))
            with self.trace.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"stage": stage, "skill": name}) + "\n")
        return "\n\n".join(sections)
