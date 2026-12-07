import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from .tree import dump


RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}")
DOWNLOADS = {"paper.md", "paper.tex", "references.bib", "paper.pdf"}


def local_file(path):
    """Accept regular artifacts in the run directory, excluding symlinks."""
    return path.is_file() and path.resolve() == path


def read_text(path):
    try:
        if local_file(path):
            return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        pass
    return ""


def read_json(path, fallback=None):
    try:
        text = read_text(path)
        return json.loads(text) if text else fallback
    except ValueError:
        return fallback


def run_path(root, name):
    if RUN_ID.fullmatch(name):
        path = root / name
        if path.is_dir() and path.resolve() == path:
            return path
    return None


def figure_paths(run):
    return sorted(path for path in (run / "figures").glob("*.png") if local_file(path))


def details(run):
    def read(relative, fallback=None):
        return read_json(run / relative, fallback)

    tree = read("bfts_tree.json") or read("evolution_tree.json", {"nodes": [], "champion": None})
    scripts = {
        path.relative_to(run).as_posix(): read_text(path)
        for path in sorted((run / "scripts").glob("exp_*.py"))
        if local_file(path)
    }
    return {
        "id": run.name,
        "summary": read("run_summary.json", {"status": "starting"}),
        "search": read("literature/search.json"),
        "papers": read("literature/papers.json", []),
        "idea": read("idea.json") or read("proposal.json"),
        "tree": tree,
        "scripts": scripts,
        "results": read("results.json"),
        "figures": [path.name for path in figure_paths(run)],
        "paper": read_text(run / "paper.md"),
        "downloads": sorted(name for name in DOWNLOADS if local_file(run / name)),
        "review_v1": read("review/review_v1.json") or read("review/cold_review.json"),
        "review_v2": read("review/review_v2.json"),
        "pdf_status": read("pdf_status.json"),
        "revision": read("review/revision_diff.json"),
    }


def launch(output, mode, topic, live_arxiv):
    command = [sys.executable, "-m", "sci_agent", "run", "--mode", mode,
               "--reserved-output", "--output", str(output), f"--topic={topic}"]
    if live_arxiv:
        command.append("--live-arxiv")
    try:
        with (output / "console.log").open("wb") as log:
            result = subprocess.run(command, cwd=Path(__file__).resolve().parent.parent,
                                    stdout=log, stderr=subprocess.STDOUT, check=False)
        summary = read_json(output / "run_summary.json", {})
        if not isinstance(summary, dict) or summary.get("status") not in {"complete", "failed"}:
            raise RuntimeError(f"Runner exited with status {result.returncode}. See console.log.")
    except (OSError, RuntimeError, ValueError) as exc:
        dump(output / "run_summary.json",
             {"status": "failed", "mode": mode, "topic": topic, "error": str(exc)})


def make_server(runs_dir, port=8765):
    root = Path(runs_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, content, mime="application/json; charset=utf-8", filename=None):
            body = content if isinstance(content, bytes) else json.dumps(content).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
            )
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            self.wfile.write(body)

        def trusted_host(self):
            return self.headers.get("Host") in {
                f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}",
            }

        def do_GET(self):
            if not self.trusted_host():
                return self.reply(403, {"error": "The console accepts local requests only"})
            route = unquote(urlsplit(self.path).path)
            if route == "/":
                return self.reply(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
            if route == "/api/runs":
                runs = []
                for entry in root.iterdir():
                    run = run_path(root, entry.name)
                    if run is None:
                        continue
                    summary = read_json(run / "run_summary.json")
                    if not isinstance(summary, dict):
                        if not local_file(run / "console.log"):
                            continue
                        summary = {"status": "starting"}
                    runs.append((run.stat().st_mtime, {**summary, "id": run.name}))
                return self.reply(200, [summary for _, summary in sorted(runs, key=lambda item: item[0], reverse=True)])
            parts = route.strip("/").split("/")
            if parts[:2] == ["api", "runs"] and len(parts) in {3, 5}:
                run = run_path(root, parts[2])
                if run is not None and len(parts) == 3:
                    return self.reply(200, details(run))
                if run is not None and parts[3] == "figures":
                    figure = next((path for path in figure_paths(run) if path.name == parts[4]), None)
                    if figure:
                        return self.reply(200, figure.read_bytes(), "image/png")
                if run is not None and parts[3] == "download" and parts[4] in DOWNLOADS:
                    artifact = run / parts[4]
                    if local_file(artifact):
                        mime = "application/pdf" if artifact.suffix == ".pdf" else "text/plain; charset=utf-8"
                        return self.reply(200, artifact.read_bytes(), mime, artifact.name)
            return self.reply(404, {"error": "Not found"})

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self.reply(400, {"error": "Invalid Content-Length"})
            if not 0 < size <= 16384:
                return self.reply(400, {"error": "Expected a request body of at most 16384 bytes"})
            # Finish reading bounded requests before closing the connection on rejection.
            body = self.rfile.read(size)
            if urlsplit(self.path).path != "/api/runs":
                return self.reply(404, {"error": "Not found"})
            if (not self.trusted_host() or
                    self.headers.get("Origin") not in {None, f"http://{self.headers.get('Host')}"}):
                return self.reply(403, {"error": "The run endpoint accepts local requests only"})
            if self.headers.get_content_type() != "application/json":
                return self.reply(415, {"error": "Expected JSON"})
            try:
                request = json.loads(body)
                mode, topic = request["mode"], request["topic"].strip()
                live_arxiv = request.get("live_arxiv", False)
                if (mode not in ("offline", "live") or not 0 < len(topic) <= 1000
                        or "\0" in topic or not isinstance(live_arxiv, bool)):
                    raise ValueError
                topic.encode("utf-8")
            except (ValueError, AttributeError, KeyError, TypeError):
                return self.reply(400, {"error": "Enter a topic and choose offline or live mode"})
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            output = root / f"{mode}-{stamp}-{uuid4().hex[:8]}"
            output.mkdir()
            (output / "console.log").touch()
            Thread(target=launch, args=(output, mode, topic, live_arxiv), daemon=True).start()
            return self.reply(202, {"id": output.name})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sci Agent | Research Console</title>
<style>
:root {
  color-scheme: light;
  --background: #f4f3ed;
  --surface: #fffef9;
  --ink: #172920;
  --muted: #4f6258;
  --line: #d7ded3;
  --accent: #245c49;
  --accent-dark: #153f32;
  --wash: #e7efe5;
  --error: #913525;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--background);
  color: var(--ink);
  font: 15px/1.6 "Instrument Sans", "Segoe UI", sans-serif;
}
main { max-width: 1260px; margin: 0 auto; padding: 30px clamp(18px, 5vw, 68px) 68px; }
h1, h2, h3, p { margin: 0; }
h1, h2 {
  font-family: "Instrument Serif", Georgia, serif;
  font-weight: 400;
  line-height: 1.12;
}
h1 { font-size: clamp(40px, 7vw, 72px); letter-spacing: -.055em; margin: 25px 0 27px; }
h2 { font-size: clamp(27px, 4vw, 41px); letter-spacing: -.035em; }
h3 { font-size: 16px; line-height: 1.45; }
a { color: var(--accent-dark); text-underline-offset: 3px; }
header { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.brand { color: var(--accent-dark); font-weight: 750; }
.brand::before {
  content: "";
  display: inline-block;
  width: 10px;
  height: 10px;
  margin-right: 9px;
  background: var(--accent);
  border-radius: 50% 50% 50% 0;
}
.history { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
#history { width: clamp(125px, 26vw, 270px); }
form {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(140px, .26fr) auto;
  align-items: end;
  gap: 11px 14px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 16px;
  padding: clamp(16px, 3vw, 27px);
  box-shadow: 0 3px 12px #1729200a;
}
label { display: grid; gap: 6px; font-size: 13px; font-weight: 650; }
input, select, button { color: inherit; font: inherit; }
input:not([type=checkbox]), select, .primary {
  min-width: 0;
  min-height: 44px;
  border: 1px solid var(--line);
  background: var(--surface);
  border-radius: 7px;
  padding: 8px 12px;
}
button { cursor: pointer; }
.primary {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
  font-weight: 700;
  padding-inline: 23px;
}
.primary:hover { background: var(--accent-dark); }
.primary:disabled { opacity: .65; cursor: wait; }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
.check { display: flex; align-items: center; gap: 8px; width: fit-content; color: var(--muted); }
input[type=checkbox] { margin: 0; accent-color: var(--accent); }
.status { color: var(--muted); margin: 12px 0 22px; min-height: 24px; overflow-wrap: anywhere; }
.status[data-state=failed] { color: var(--error); }
nav {
  display: flex;
  gap: clamp(9px, 3vw, 33px);
  border-bottom: 1px solid var(--line);
  overflow-x: auto;
  margin-bottom: 20px;
}
nav button {
  border: 0;
  border-bottom: 3px solid transparent;
  background: transparent;
  color: var(--muted);
  font-size: 14px;
  font-weight: 650;
  padding: 12px 3px;
  white-space: nowrap;
}
nav button[aria-selected=true] { color: var(--accent-dark); border-color: var(--accent); }
[hidden] { display: none !important; }
.card {
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--surface);
  padding: clamp(17px, 3vw, 28px);
}
.stack { display: grid; gap: 13px; }
.heading { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; flex-wrap: wrap; }
.muted, small, figcaption { color: var(--muted); }
.source { font-size: 13px; }
.papers { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.papers h3 { margin-bottom: 5px; }
.papers details { margin-top: 12px; }
summary { cursor: pointer; font-weight: 650; color: var(--accent-dark); }
.record { margin: 0; overflow-wrap: anywhere; }
.record dt { margin-top: 15px; font-weight: 700; }
.record dd { margin: 2px 0 0; }
.record .record dt { margin-top: 6px; color: var(--muted); }
.record p { white-space: pre-wrap; }
.record ul { margin: 5px 0; padding-left: 21px; }
.record li + li { margin-top: 7px; }
.split { display: grid; grid-template-columns: minmax(0, 1.6fr) minmax(0, 1fr); gap: 13px; align-items: start; }
.controls { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.controls a { font-size: 13px; font-weight: 650; }
.results { display: grid; gap: 15px; }
.table-scroll { overflow: auto; }
table { border-collapse: collapse; width: 100%; font-size: 14px; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 7px 10px; border: 1px solid var(--line); }
th { background: var(--wash); }
pre {
  margin: 10px 0 0;
  max-height: 460px;
  padding: 14px;
  overflow: auto;
  border-radius: 7px;
  background: var(--background);
  font: 12px/1.55 "IBM Plex Mono", Consolas, monospace;
}
.stage-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
.branch { list-style: none; padding-left: 14px; border-left: 1px solid var(--line); }
.branch button { display: flex; gap: 7px; align-items: center; margin: 5px 0; }
.branch button[aria-pressed="true"] { outline: 2px solid var(--accent-dark); }
.badge { border-radius: 12px; background: var(--wash); padding: 1px 7px; }
.badge.buggy { color: var(--error); }
.badge.ok { color: var(--accent-dark); }
.addition { color: var(--accent-dark); }
.removal { color: var(--error); }
figure { margin: 0; }
figure img { display: block; width: 100%; border-radius: 4px; background: #fff; }
figcaption { font-size: 13px; margin-top: 5px; }
article { display: grid; gap: 14px; overflow-wrap: anywhere; }
article h2 { margin: 9px 0 4px; }
article h3 { font-size: 20px; margin-top: 8px; }
article p { white-space: pre-line; }
@media (max-width: 740px) {
  .split, .papers { grid-template-columns: 1fr; }
  form { grid-template-columns: minmax(0, 1fr) auto; }
  .topic { grid-column: 1 / -1; }
  .check { grid-column: 1 / -1; }
}
</style>
</head>
<body>
<main>
  <header>
    <div class="brand">Sci Agent</div>
    <label class="history">Run history <select id="history"><option value="">No runs yet</option></select></label>
  </header>
  <h1>Research Console</h1>
  <form id="run">
    <label class="topic">Research topic
      <input id="topic" required maxlength="1000" placeholder="Adaptive context compression for long-horizon agents">
    </label>
    <label>Mode
      <select id="mode"><option value="offline">Offline</option><option value="live">Live</option></select>
    </label>
    <button id="start" class="primary" type="submit">Start research</button>
    <label id="arxiv-option" class="check"><input type="checkbox" id="live-arxiv"> Search arXiv in offline mode</label>
  </form>
  <p id="status" class="status" role="status">Loading runs…</p>
  <nav role="tablist" aria-label="Research artifacts">
    <button id="ideation-tab" role="tab" aria-controls="ideation" aria-selected="true">Stage 1 Ideation</button>
    <button id="experiments-tab" role="tab" aria-controls="experiments" aria-selected="false" tabindex="-1">Stage 2 BFTS Tree</button>
    <button id="paper-tab" role="tab" aria-controls="paper" aria-selected="false" tabindex="-1">Stage 3 Paper &amp; Figures</button>
    <button id="review-tab" role="tab" aria-controls="review-panel" aria-selected="false" tabindex="-1">Stage 4 ICLR Review</button>
  </nav>
  <section id="ideation" class="stack" role="tabpanel" aria-labelledby="ideation-tab" tabindex="0">
    <div class="split">
      <div class="card"><h2>Selected idea</h2><div id="idea-content"></div></div>
      <div class="card"><h2>Candidate ranking</h2><div id="candidates"></div></div>
    </div>
    <div class="heading"><h2>Retrieved papers</h2><p id="source" class="muted source"></p></div>
    <div id="query-rounds"></div>
    <div id="paper-list" class="papers"><p class="muted">Start a run to retrieve literature.</p></div>
  </section>
  <section id="experiments" class="stack" role="tabpanel" aria-labelledby="experiments-tab" tabindex="0" hidden>
    <div class="heading"><h2>Experiment evolution</h2><p id="champion" class="source muted"></p></div>
    <div id="stage-tree" class="stage-grid"></div>
    <div class="split">
      <div class="card">
        <div id="node-details"></div>
      </div>
      <div class="card results" id="results"></div>
    </div>
  </section>
  <section id="paper" class="stack" role="tabpanel" aria-labelledby="paper-tab" tabindex="0" hidden>
    <div class="heading"><h2>Final manuscript</h2><div id="downloads" class="controls"></div></div>
    <p id="pdf-status" class="muted"></p>
    <div id="figures" class="papers"></div>
    <article id="manuscript" class="card"></article>
  </section>
  <section id="review-panel" class="stack" role="tabpanel" aria-labelledby="review-tab" tabindex="0" hidden>
    <div class="card"><h2>Review scores</h2><div id="review-scores"></div></div>
    <div class="split">
      <div class="card"><h3>Initial review</h3><div id="review-v1"></div></div>
      <div class="card"><h3>Independent re-review</h3><div id="review-v2"></div></div>
    </div>
    <div class="card"><h3>Revision diff</h3><div id="revision"></div></div>
  </section>
</main>
<script>
const byId = id => document.getElementById(id);
const node = (tag, text, className) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
};
const pretty = key => key.replaceAll("_", " ").replace(/^./, character => character.toUpperCase());
const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
let activeRun = "";
let activeNode = "";
let latestDetail = "";
let requestNumber = 0;

function setTab(active, focus = false) {
  for (const tab of tabs) {
    const selected = tab === active;
    tab.setAttribute("aria-selected", selected);
    tab.tabIndex = selected ? 0 : -1;
    byId(tab.getAttribute("aria-controls")).hidden = !selected;
  }
  if (focus) active.focus();
}
for (const [index, tab] of tabs.entries()) {
  tab.onclick = () => setTab(tab);
  tab.onkeydown = event => {
    const steps = {ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: tabs.length - 1};
    if (!Object.hasOwn(steps, event.key)) return;
    event.preventDefault();
    setTab(tabs[(steps[event.key] + tabs.length) % tabs.length], true);
  };
}

async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

const message = text => node("p", text, "muted");

function record(value) {
  if (Array.isArray(value)) {
    const list = node("ul");
    for (const item of value) {
      const entry = node("li");
      entry.append(record(item));
      list.append(entry);
    }
    return list;
  }
  if (value && typeof value === "object") {
    const fields = node("dl", undefined, "record");
    for (const [key, item] of Object.entries(value)) {
      const body = node("dd");
      body.append(record(item));
      fields.append(node("dt", pretty(key)), body);
    }
    return fields;
  }
  return node("p", value == null ? "—" : String(value));
}

function table(headers, rows) {
  const wrapper = node("div", undefined, "table-scroll");
  const element = node("table");
  const heading = element.createTHead().insertRow();
  for (const label of headers) {
    const cell = node("th", label);
    cell.scope = "col";
    heading.append(cell);
  }
  const body = element.createTBody();
  for (const row of rows) {
    const line = body.insertRow();
    for (const item of row) line.insertCell().textContent = item ?? "—";
  }
  wrapper.append(element);
  return wrapper;
}

function diffBlock(text) {
  const content = node("pre");
  for (const line of text.split("\n")) {
    const tone = line.startsWith("+") ? "addition" : line.startsWith("-") ? "removal" : "";
    content.append(node("span", line + "\n", tone));
  }
  return content;
}

function collapsible(label, content) {
  const element = node("details");
  element.append(node("summary", label), content);
  return element;
}

function showPapers(papers, search) {
  const sources = {arxiv: "Live arXiv search", file: "Imported literature", offline_fixture: "Offline literature fixture"};
  const label = search ? sources[search.source] || "Literature source" : "";
  byId("source").textContent = label ? label + " · " + papers.length + " papers" : "";
  const list = byId("paper-list");
  list.replaceChildren();
  for (const paper of papers) {
    const card = node("article", undefined, "card");
    const heading = node("h3", paper.title);
    if (/^(?:[a-z.-]+\/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?$/i.test(paper.arxiv_id ?? "")) {
      const link = node("a", paper.title);
      link.href = "https://arxiv.org/abs/" + paper.arxiv_id;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      heading.replaceChildren(link);
    }
    const metadata = [paper.year, ...(paper.authors ?? []), paper.cite_key].filter(Boolean);
    card.append(heading, node("small", metadata.join(" · ")));
    if (paper.abstract) card.append(collapsible("Abstract", node("p", paper.abstract)));
    list.append(card);
  }
  if (!papers.length) list.append(message("Retrieved papers will appear here."));
}

const stageNames = {
  initial_impl: "2.1 Initial implementation",
  baseline_tuning: "2.2 Baseline tuning",
  creative_research: "2.3 Creative research",
  ablation_and_plotting: "2.4 Ablation and plotting"
};

function showNode(data) {
  const detail = byId("node-details");
  const nodes = data.tree.nodes ?? [];
  const champion = data.tree.champion?.node_id ?? data.tree.champion;
  if (!nodes.some(item => item.node_id === activeNode)) activeNode = champion ?? nodes.at(-1)?.node_id;
  byId("champion").textContent = champion ? "Selected experiment " + champion : "";
  const stages = data.tree.stages ?? (nodes.length ? [{id: "legacy", stage_best_node: champion}] : []);
  function branch(group, parent) {
    const list = node("ul", undefined, "branch");
    for (const item of group.filter(entry => parent ? entry.parent_id === parent.node_id :
      !group.some(candidate => candidate.node_id === entry.parent_id))) {
      const row = node("li");
      const button = node("button", [item.node_id, item.action].filter(Boolean).join(" "));
      button.type = "button";
      button.dataset.nodeId = item.node_id;
      button.setAttribute("aria-pressed", item.node_id === activeNode);
      button.append(node("span", item.status, "badge " + item.status));
      button.onclick = () => {
        activeNode = item.node_id;
        showNode(data);
        byId("stage-tree").querySelector('[aria-pressed="true"]')?.focus();
      };
      row.append(button);
      if (group.some(child => child.parent_id === item.node_id)) row.append(branch(group, item));
      list.append(row);
    }
    return list;
  }
  byId("stage-tree").replaceChildren(...stages.map(stage => {
    const card = node("section", undefined, "card");
    card.append(node("h3", stageNames[stage.id] ?? "Previous run"));
    if (stage.seed) card.append(node("p", "Seed " + stage.seed, "muted"));
    if (stage.stage_best_node) card.append(node("p", "Winner " + stage.stage_best_node, "muted"));
    card.append(branch(nodes.filter(item => (item.stage ?? "legacy") === stage.id)));
    return card;
  }));
  const selected = nodes.find(item => item.node_id === activeNode);
  if (!selected) {
    detail.replaceChildren(message("Code and metrics appear after execution."));
    return;
  }
  const {node_id, code_path, code_diff, ...metadata} = selected;
  detail.replaceChildren(node("h3", node_id), record(metadata));
  if (code_path in data.scripts) {
    detail.append(collapsible("Python source", node("pre", data.scripts[code_path])));
  }
  if (code_diff) detail.append(collapsible("Code diff", diffBlock(code_diff)));
}

function imageFigure(filename, runUrl, caption) {
  const figure = node("figure");
  const image = node("img");
  image.src = runUrl + "/figures/" + encodeURIComponent(filename);
  image.alt = caption;
  image.loading = "lazy";
  const link = node("a");
  link.href = image.src;
  link.target = "_blank";
  link.rel = "noopener";
  link.append(image);
  figure.append(link, node("figcaption", caption));
  return figure;
}

function showResults(data, runUrl) {
  const results = byId("results");
  results.replaceChildren(node("h3", "Selected results"));
  if (!data.results) results.append(message("Result tables will appear here."));
  else {
    const {primary_metric, main_table, ablation_table, failure_analysis} = data.results;
    results.append(record({primary_metric}));
    for (const [label, rows] of [["Baseline comparison", main_table], ["Ablations", ablation_table]]) {
      if (!rows?.length) continue;
      const keys = [...new Set(rows.flatMap(Object.keys))];
      results.append(node("h3", label), table(keys.map(pretty), rows.map(row => keys.map(key => row[key]))));
    }
    if (failure_analysis) results.append(collapsible("Failure analysis", record(failure_analysis)));
  }
  byId("figures").replaceChildren(...data.figures.map(filename => {
    const card = node("div", undefined, "card");
    card.append(imageFigure(filename, runUrl, pretty(filename.replace(/\.png$/i, "").replaceAll("-", " "))));
    return card;
  }));
}

function markdownCells(line) {
  return line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map(cell => cell.trim().replaceAll("\\|", "|"));
}

function showPaper(data, runUrl) {
  byId("downloads").replaceChildren(...data.downloads.map(filename => {
    const link = node("a", filename);
    link.href = runUrl + "/download/" + filename;
    return link;
  }));
  const article = byId("manuscript");
  article.replaceChildren();
  if (!data.paper) article.append(message("The final paper will appear here."));
  else {
    for (const block of data.paper.trim().split(/\n\s*\n/)) {
      const heading = block.match(/^(#{1,6}) (.+)$/);
      const figure = block.match(/^!\[([^\]]*)\]\(figures\/([^)]+)\)$/);
      const lines = block.split("\n");
      if (heading) article.append(node(heading[1].length === 1 ? "h2" : "h3", heading[2]));
      else if (figure && data.figures.includes(figure[2])) {
        article.append(imageFigure(figure[2], runUrl, figure[1]));
      } else if (lines[0].startsWith("|") && /^\s*\|[\s|:-]+\|\s*$/.test(lines[1] ?? "")) {
        article.append(table(markdownCells(lines[0]), lines.slice(2).map(markdownCells)));
      } else article.append(node("p", block));
    }
  }
  byId("pdf-status").textContent = data.pdf_status ? "PDF " + pretty(data.pdf_status.status) : "";
}

function showReview(data) {
  const {review_v1, review_v2, revision} = data;
  byId("review-v1").replaceChildren(review_v1 ? record(review_v1) : message("Initial review pending."));
  byId("review-v2").replaceChildren(review_v2 ? record(review_v2) : message("Re-review pending."));
  const dimensions = Object.keys(review_v1?.scores ?? {});
  byId("review-scores").replaceChildren(dimensions.length ? table(
    ["Dimension", "Initial", "Re-review"],
    dimensions.map(key => [key, review_v1.scores[key], review_v2?.scores?.[key] ?? "Pending"])
  ) : message("Review scores pending."));
  byId("revision").replaceChildren(revision?.diff ? diffBlock(revision.diff) :
    message(revision ? "No text changes." : "Revision pending."));
}

function render(data, path) {
  const {summary, papers, search, idea} = data;
  const statusText = [summary.topic || data.id, pretty(summary.status || "starting"), summary.stage, summary.error];
  byId("status").textContent = statusText.filter(Boolean).join(" ? ");
  byId("status").dataset.state = summary.status;
  showPapers(papers, search);
  const {candidates, ...selected} = idea ?? {};
  byId("idea-content").replaceChildren(idea ? record(selected) : message("Selected idea pending."));
  byId("candidates").replaceChildren(...(candidates ?? []).map(item =>
    collapsible(item.title, record(item))));
  byId("query-rounds").replaceChildren(...(search?.rounds?.length ? [
    collapsible("Search rounds", record({rounds: search.rounds}))
  ] : []));
  showNode(data);
  showResults(data, path);
  showPaper(data, path);
  showReview(data);
}

async function refresh(force = false) {
  const sequence = ++requestNumber;
  try {
    const runs = await request("/api/runs");
    if (sequence !== requestNumber) return;
    if (!runs.some(item => item.id === activeRun)) activeRun = runs[0]?.id ?? "";
    const options = runs.map(item => new Option(item.topic || item.id, item.id));
    const history = byId("history");
    history.replaceChildren(...(options.length ? options : [new Option("No runs yet", "")]));
    if (!activeRun) {
      byId("status").textContent = "No research runs yet.";
      return;
    }
    history.value = activeRun;
    const current = runs.find(item => item.id === activeRun);
    const stamp = activeRun + "/" + current.status;
    if (!force && stamp === latestDetail && ["complete", "failed"].includes(current.status)) return;
    const path = "/api/runs/" + encodeURIComponent(activeRun);
    const data = await request(path);
    if (sequence !== requestNumber) return;
    render(data, path);
    latestDetail = data.id + "/" + data.summary.status;
  } catch (error) {
    if (sequence === requestNumber) byId("status").textContent = error.message;
  }
}

byId("history").onchange = () => { activeRun = byId("history").value; activeNode = ""; refresh(true); };
byId("mode").onchange = () => { byId("arxiv-option").hidden = byId("mode").value === "live"; };
byId("run").onsubmit = async event => {
  event.preventDefault();
  const button = byId("start");
  const mode = byId("mode").value;
  button.disabled = true;
  try {
    const submission = {mode, topic: byId("topic").value, live_arxiv: mode === "offline" && byId("live-arxiv").checked};
    const data = await request("/api/runs", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(submission),
    });
    activeRun = data.id;
    activeNode = "";
    setTab(tabs[0]);
    await refresh(true);
  } catch (error) {
    byId("status").textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
refresh(true);
setInterval(() => refresh(), 2500);
</script>
</body>
</html>"""
