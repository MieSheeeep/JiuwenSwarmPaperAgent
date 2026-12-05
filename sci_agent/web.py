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


RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}\Z")
FIGURES = {"evolution_curve.png", "error_slice_recovery.png"}


def read_json(path, fallback=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return fallback


def run_path(root, name):
    if RUN_ID.fullmatch(name):
        path = root / name
        if path.is_dir() and path.resolve() == path:
            return path
    return None


def launch(output, mode, topic):
    with (output / "console.log").open("wb") as log:
        try:
            command = [sys.executable, "-m", "sci_agent", "run", "--mode", mode,
                       "--reserved-output", "--output", str(output)]
            if topic:
                command.extend(["--topic", topic])
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
            if result.returncode and not (output / "run_summary.json").exists():
                raise RuntimeError(f"Runner exited with status {result.returncode}")
        except (OSError, RuntimeError) as exc:
            dump(output / "run_summary.json", {"status": "failed", "mode": mode, "error": str(exc)})


def make_server(runs_dir, port=8765):
    root = Path(runs_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, content, mime="application/json; charset=utf-8"):
            body = content if isinstance(content, bytes) else json.dumps(content).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            route = unquote(urlsplit(self.path).path)
            if route == "/":
                return self.reply(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
            if route == "/api/runs":
                runs = []
                for entry in sorted(root.iterdir(), key=lambda path: path.stat().st_mtime, reverse=True):
                    path = run_path(root, entry.name)
                    if path is None:
                        continue
                    summary = read_json(path / "run_summary.json")
                    if summary is not None or (path / "console.log").is_file():
                        runs.append({"id": path.name, **(summary or {"status": "starting"})})
                return self.reply(200, runs)
            parts = route.strip("/").split("/")
            if parts[:2] == ["api", "runs"] and len(parts) in {3, 5}:
                path = run_path(root, parts[2])
                if path is not None and len(parts) == 3:
                    paper = path / "paper.md"
                    return self.reply(200, {
                        "id": path.name, "summary": read_json(path / "run_summary.json", {"status": "starting"}),
                        "tree": read_json(path / "evolution_tree.json", {"nodes": [], "champion": None}),
                        "paper": paper.read_text(encoding="utf-8") if paper.is_file() else "",
                        "review": read_json(path / "cold_review.json"),
                        "figures": sorted(name for name in FIGURES if (path / "figures" / name).is_file()),
                    })
                if path is not None and len(parts) == 5 and parts[3] == "figures" and parts[4] in FIGURES:
                    figure = path / "figures" / parts[4]
                    if figure.is_file():
                        return self.reply(200, figure.read_bytes(), "image/png")
            return self.reply(404, {"error": "Not found"})

        def do_POST(self):
            if urlsplit(self.path).path != "/api/runs":
                return self.reply(404, {"error": "Not found"})
            allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            if (self.headers.get("Host") not in allowed or
                    self.headers.get("Origin") not in {None, *(f"http://{host}" for host in allowed)}):
                return self.reply(403, {"error": "The run endpoint accepts local requests only"})
            if self.headers.get_content_type() != "application/json":
                return self.reply(415, {"error": "Expected JSON"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192:
                    raise ValueError
                request = json.loads(self.rfile.read(size))
                mode, topic = request["mode"], request.get("topic", "").strip()
                if mode not in ("demo", "live") or len(topic) > 1000:
                    raise ValueError
            except (ValueError, AttributeError, KeyError, TypeError):
                return self.reply(400, {"error": "Expected a demo/live mode and optional topic"})
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            output = root / f"{mode}-{stamp}-{uuid4().hex[:8]}"
            output.mkdir()
            (output / "console.log").touch()
            Thread(target=launch, args=(output, mode, topic), daemon=True).start()
            return self.reply(202, {"id": output.name})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sci Agent | Research Console</title>
<style>
:root{color-scheme:light;--bg:#edf1f5;--paper:#fcfdff;--ink:#152433;--muted:#526678;--line:#d5dfe8;--accent:#075b68;--soft:#e0f1ef}
[data-theme=dark]{color-scheme:dark;--bg:#101821;--paper:#172330;--ink:#e9f0f7;--muted:#aabbd0;--line:#304252;--accent:#7de0d4;--soft:#1a363a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,sans-serif}
main{max-width:1320px;margin:auto;padding:40px clamp(18px,5vw,68px) 70px}
header{display:flex;align-items:flex-start;justify-content:space-between;gap:16px}
h1,h2,h3,p{margin:0}h1{font:clamp(34px,6vw,65px)/1 Georgia,serif;letter-spacing:-.045em;margin:8px 0 11px}
h2{font:25px/1.2 Georgia,serif;margin-bottom:15px}h3{font-size:14px;margin:15px 0 6px}
small,.muted{color:var(--muted)}.brand{color:var(--accent);font-weight:750;letter-spacing:.08em}
.controls,.card{background:var(--paper);border:1px solid var(--line);border-radius:15px;padding:20px}
.controls{display:flex;align-items:end;gap:12px;flex-wrap:wrap;margin:28px 0 12px}
label{display:grid;gap:4px;font-size:13px;font-weight:650}.topic{flex:1;min-width:200px}
button,select,input{font:inherit;color:var(--ink);padding:8px 12px;border:1px solid var(--line);border-radius:8px;background:var(--paper);min-height:40px}
button{cursor:pointer}button:hover,button[aria-pressed=true]{border-color:var(--accent);background:var(--soft)}
.primary{background:var(--soft);color:var(--accent);font-weight:750}
.status{margin:0 0 18px;color:var(--muted);min-height:24px;overflow-wrap:anywhere}
.grid{display:grid;grid-template-columns:minmax(290px,.85fr) minmax(0,1.15fr);gap:16px;margin-bottom:16px}
.sidebar,.wide{min-width:0}.node{display:block;text-align:left;width:100%;border-left:5px solid #64748b}
.node.draft{border-left-color:#3585d4}.node.debug{border-left-color:#c47a2a}.node.improve{border-left-color:#8c68c4}.node.champion{border-left-color:#21a68b}
.tree{list-style:none;margin:0;padding:0}.tree .tree{padding-left:14px;margin:6px 0 0 8px;border-left:1px solid var(--line)}
.tree li{margin:6px 0}.node small{display:block}.plots{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:16px}
.plots img{display:block;width:100%;border-radius:8px;background:white}
.metrics{display:flex;gap:10px;flex-wrap:wrap}.metric{padding:8px 12px;border-radius:8px;background:var(--soft)}
.metric strong{display:block}.text{white-space:pre-wrap;overflow-wrap:anywhere}
pre{background:var(--bg);border-radius:8px;padding:12px;overflow:auto;max-height:340px;margin:0;font-size:12px}
.add{color:var(--accent)}.remove{color:#c36554}article{max-width:78ch}article p{margin:0 0 10px}
.lower{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(220px,1fr);gap:16px}
[hidden]{display:none!important}
@media(max-width:760px){.grid,.plots,.lower{grid-template-columns:1fr}}
</style>
</head>
<body><main>
<header><div><div class="brand">SCI AGENT</div><h1>Research Console</h1>
<p class="muted">Diagnose errors, evolve experiments, and inspect the held-out results.</p></div>
<button id="theme" type="button">Theme</button></header>
<form id="run" class="controls">
<label>Mode<select id="mode"><option value="demo">Demo</option><option value="live">Live</option></select></label>
<label class="topic">Research topic<input id="topic" maxlength="1000" placeholder="Use the benchmark default"></label>
<button class="primary">Start run</button>
<label>Run history<select id="history"><option value="">Select a run</option></select></label>
</form>
<p id="status" class="status" role="status">Loading runs...</p>
<div class="grid">
<section class="card sidebar"><h2>SolutionTree</h2><div id="tree" class="muted">Start a run to see its lineage.</div></section>
<section class="card wide"><h2 id="node-title">Experiment detail</h2><div id="detail" class="muted">Select a node to inspect its evidence.</div></section>
</div>
<div id="plots" class="plots" hidden></div>
<div class="lower">
<section class="card"><h2>Manuscript</h2><article id="paper" class="text">The final paper will appear here.</article></section>
<section class="card"><h2>Cold review</h2><div id="review" class="text">Review appears after writing.</div></section>
</div>
</main>
<script>
const $ = id => document.getElementById(id);
let runId = "", activeNode = "";
const create = (tag, value, className) => {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = value;
  if (className) element.className = className;
  return element;
};
function theme(value) {
  document.documentElement.dataset.theme = value;
  localStorage.setItem("sci-theme", value);
  $("theme").textContent = value === "dark" ? "Light theme" : "Dark theme";
}
theme(localStorage.getItem("sci-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("theme").onclick = () => theme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
async function request(path, options) {
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || response.statusText);
  return value;
}
function field(parent, title, value) {
  parent.append(create("h3", title));
  const text = typeof value === "string" ? value : Object.entries(value).map(
    ([key, item]) => key.replaceAll("_", " ") + ": " + item).join("\n");
  parent.append(create("div", text, "text"));
}
function showNode(node, nodes) {
  const detail = $("detail");
  detail.replaceChildren();
  $("node-title").textContent = node ? "Experiment " + node.node_id : "Experiment detail";
  if (!node) {
    detail.textContent = "Select a node to inspect its evidence.";
    return;
  }
  const metrics = create("div", undefined, "metrics");
  let parent = nodes.find(item => item.node_id === node.parent_id);
  if (parent?.status === "failed") parent = nodes.find(item => item.node_id === parent.parent_id);
  for (const [key, label] of [["diag_metrics","Diagnostic"],["select_metrics","Selection"],["test_metrics","Held-out"]]) {
    const score = node[key]?.accuracy;
    if (score === undefined) continue;
    const item = create("div", label, "metric");
    const previous = parent?.[key]?.accuracy;
    const delta = previous === undefined ? "" : " (" + ((score - previous) * 100).toFixed(2) + " pp)";
    item.append(create("strong", (score * 100).toFixed(2) + "%" + delta));
    metrics.append(item);
  }
  detail.append(metrics);
  field(detail,"Hypothesis",node.hypothesis);
  if (node.diagnosis?.assessment) field(detail,"Failure diagnosis",node.diagnosis.assessment);
  if (Object.keys(node.error_slices).length) {
    const slices = Object.entries(node.error_slices).map(([name,s]) => name.replaceAll("_"," ") +
      " | " + s.errors + "/" + s.n + " errors").join("\n");
    field(detail,"Diagnostic slices",slices);
  }
  detail.append(create("h3","Python diff"));
  const code = create("pre");
  for (const line of node.code_diff.split("\n")) {
    code.append(create("span", line + "\n", line.startsWith("+") ? "add" : line.startsWith("-") ? "remove" : ""));
  }
  detail.append(code);
}
function showTree(tree) {
  const container = $("tree");
  const nodes = tree.nodes;
  container.replaceChildren();
  if (!nodes.length) {
    container.textContent = "Waiting for experiment nodes.";
    showNode(null, nodes);
    return;
  }
  const winner = tree.champion?.node_id;
  if (!nodes.some(node => node.node_id === activeNode)) activeNode = winner || nodes.at(-1).node_id;
  function branch(parentId) {
    const list = create("ul",undefined,"tree");
    for (const node of nodes.filter(item => item.parent_id === parentId)) {
      const item = create("li");
      const champion = node.node_id === winner;
      const button = create("button","v" + node.generation + " / " + node.node_id,
        "node " + node.operator + (champion ? " champion" : ""));
      button.setAttribute("aria-pressed",node.node_id === activeNode);
      button.append(create("small",node.operator + " / " + node.status + (champion ? " / Champion" : "")));
      button.onclick = () => { activeNode = node.node_id; showTree(tree); };
      item.append(button);
      if (nodes.some(child => child.parent_id === node.node_id)) item.append(branch(node.node_id));
      list.append(item);
    }
    return list;
  }
  container.append(branch(null));
  showNode(nodes.find(node => node.node_id === activeNode), nodes);
}
function showPaper(markdown) {
  const article = $("paper");
  if (!markdown) { article.textContent = "The final paper will appear here."; return; }
  article.replaceChildren();
  for (const block of markdown.trim().split(/\n\n+/)) {
    if (block.startsWith("# ")) article.append(create("h2",block.slice(2)));
    else if (block.startsWith("## ")) article.append(create("h3",block.slice(3)));
    else if (!block.startsWith("![")) article.append(create("p",block));
  }
}
async function load(id) {
  const path = "/api/runs/" + encodeURIComponent(id);
  const data = await request(path);
  if (id !== runId) return;
  $("status").textContent = id + " / " + data.summary.status + (data.summary.error ? " / " + data.summary.error : "");
  showTree(data.tree);
  showPaper(data.paper);
  $("review").textContent = data.review ?
    (Array.isArray(data.review.findings) ? data.review.findings.join("\n\n") : JSON.stringify(data.review,null,2))
    : "Review appears after writing.";
  const plots = $("plots");
  plots.hidden = !data.figures.length;
  plots.replaceChildren(...data.figures.map(name => {
    const caption = name.startsWith("evolution") ? "Evolution curve" : "Slice recovery";
    const section = create("section",undefined,"card");
    const img = create("img");
    img.src = path + "/figures/" + name;
    img.alt = caption;
    section.append(create("h2",caption),img);
    return section;
  }));
}
async function refresh(force = false) {
  try {
    const runs = await request("/api/runs");
    const selected = runs.find(item => item.id === runId);
    $("history").replaceChildren(new Option("Select a run",""), ...runs.map(
      item => new Option(item.id + " / " + item.status, item.id)));
    if (!runId && runs.length) runId = runs[0].id;
    if (!runId) { $("status").textContent = "No runs yet."; return; }
    $("history").value = runId;
    if (force || !selected || ["starting","running"].includes(selected.status) ||
        !$("status").textContent.startsWith(runId + " / " + selected.status)) await load(runId);
  } catch (error) { $("status").textContent = error.message; }
}
$("history").onchange = () => { runId = $("history").value; activeNode = ""; refresh(true); };
$("run").onsubmit = async event => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    const data = await request("/api/runs",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({mode:$("mode").value,topic:$("topic").value})});
    runId = data.id;
    activeNode = "";
    await refresh(true);
  } catch (error) { $("status").textContent = error.message; }
  finally { button.disabled = false; }
};
refresh(true);
setInterval(refresh, 2500);
</script></body></html>"""

