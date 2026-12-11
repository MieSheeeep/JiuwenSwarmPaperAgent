import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from .context_budget import contains_cjk
from .control import (BUDGET_PRESETS as PRESET_CONFIGS, LEGACY_STAGES, STAGE_ORDER,
                      STAGE_TO_START, add_supplement, validate_hyperparams,
                      write_control, write_json)
from .events import read_events
from .tree import dump


RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}")
DOWNLOADS = {"paper.md", "paper.tex", "references.bib", "paper.pdf"}
LITERATURE_SOURCES = ("arxiv", "openalex_intl", "openalex_zh")
LITERATURE_SUFFIXES = {".json", ".xml", ".atom", ".bib"}
BUDGET_PRESETS = {"quick", "standard", "deep"}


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


def literature_summary(papers, review):
    """Aggregate source coverage for the stage-2 panel and run summary."""
    by_source = {}
    for paper in papers or []:
        if not isinstance(paper, dict):
            continue
        source = paper.get("source_db") or "offline_fixture"
        by_source[source] = by_source.get(source, 0) + 1
    accepted = 0
    if isinstance(review, dict):
        try:
            accepted = int(review.get("accepted") or 0)
        except (TypeError, ValueError):
            accepted = 0
    return {"total": len(papers or []), "by_source": by_source, "accepted": accepted}


def details(run):
    def read(relative, fallback=None):
        return read_json(run / relative, fallback)

    tree = read("bfts_tree.json") or read("evolution_tree.json", {"nodes": [], "champion": None})
    scripts = {
        path.relative_to(run).as_posix(): read_text(path)
        for path in sorted((run / "scripts").glob("exp_*.py"))
        if local_file(path)
    }
    papers = read("literature/papers.json", []) or []
    if isinstance(papers, list):
        for paper in papers:
            if isinstance(paper, dict):
                paper.setdefault("reading_scope", "abstract")
    review = read("literature/review.json")
    brief = read("brief.json", {}) or {}
    preset_name = str(brief.get("budget_preset") or "standard")
    stage_budgets = (read("stage_budgets.json")
                     or brief.get("stage_budgets")
                     or PRESET_CONFIGS.get(preset_name, PRESET_CONFIGS["standard"])["stage_budgets"])
    return {
        "id": run.name,
        "summary": read("run_summary.json", {"status": "starting"}),
        "search": read("literature/search.json"),
        "papers": papers,
        "idea": read("idea.json") or read("proposal.json"),
        "topic_breakdown": read("topic_breakdown.json"),
        "literature_review": review,
        "literature_summary": literature_summary(papers, review),
        "literature_filter": read("literature/filtered.json"),
        "method_spec": read("method_spec.json"),
        "analysis": read("analysis.json"),
        "brief": brief,
        "stage_budgets": stage_budgets,
        "revisions": read("revisions.json", []),
        "progress": spent_usage(run),
        "tree": tree,
        "scripts": scripts,
        "results": read("results.json"),
        "figures": [path.name for path in figure_paths(run)],
        "paper": read_text(run / "paper.md"),
        "paper_tex": read_text(run / "paper.tex"),
        "downloads": sorted(name for name in DOWNLOADS if local_file(run / name)),
        "review_v1": read("review/review_v1.json") or read("review/cold_review.json"),
        "review_v2": read("review/review_v2.json"),
        "pdf_status": read("pdf_status.json"),
        "revision": read("review/revision_diff.json"),
        "revision_v2": read("review/revision_diff_v2.json"),
    }


SETTINGS_PATH = Path(__file__).resolve().parent.parent / ".sci_agent_local.json"
SETTINGS_KEYS = ("provider", "api_base_url", "model_name", "vision_model_name",
                 "vision_api_base_url", "api_key")
STAGE_ARTIFACTS = {
    "topic_breakdown": ["topic_breakdown.json", "idea.json"],
    "literature": ["literature/search.json", "literature/papers.json",
                   "literature/review.json", "references.bib"],
    "method": ["method_spec.json", "bfts_tree.json", "results.json"],
    "writing": ["paper.md", "paper.tex", "review/review_v1.json", "review/review_v2.json"],
    "analysis": ["analysis.json"],
}


def load_settings():
    data = read_json(SETTINGS_PATH, {})
    return data if isinstance(data, dict) else {}


def save_settings(update):
    current = load_settings()
    for key in SETTINGS_KEYS:
        if key not in update:
            continue
        value = update[key]
        if key == "api_key" and not str(value or "").strip():
            continue
        current[key] = value
    SETTINGS_PATH.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    return current


def masked_settings():
    current = load_settings()
    key = str(current.get("api_key") or "")
    modules = {}
    for name in ("numpy", "scipy", "sklearn", "matplotlib", "pytest"):
        try:
            importlib.import_module(name)
        except (ImportError, OSError):
            modules[name] = False
        else:
            modules[name] = True
    tools = {name: shutil.which(name) is not None for name in ("xelatex", "pdflatex", "bibtex")}
    return {
        "provider": current.get("provider", "deepseek"),
        "api_base_url": current.get("api_base_url", ""),
        "model_name": current.get("model_name", ""),
        "vision_model_name": current.get("vision_model_name", ""),
        "vision_api_base_url": current.get("vision_api_base_url", ""),
        "has_api_key": bool(key),
        "api_key_hint": (key[:4] + "***" + key[-4:]) if len(key) >= 8 else ("***" if key else ""),
        "doctor": {"dependencies": modules, "latex_tools": tools},
    }


def spent_usage(run):
    calls = tokens = 0
    for line in read_text(run / "llm_calls.jsonl").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        calls += 1
        usage = event.get("usage") or {}
        try:
            tokens += int(usage.get("total_tokens") or 0)
        except (TypeError, ValueError):
            pass
    return {"spent_calls": calls, "spent_tokens": tokens}


def bundle_bytes(run):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(run.rglob("*")):
            if not local_file(path):
                continue
            relative = path.relative_to(run).as_posix()
            if relative.startswith("history/") or relative in {"console.log", "control.json"}:
                continue
            archive.write(path, relative)
    return buffer.getvalue()


def write_resume_plan(run, *, resume=True, start_from=None, only_stage=None):
    dump(run / "resume_plan.json", {"resume": bool(resume), "start_from": start_from,
                                    "only_stage": only_stage})


def launch_control(run, summary):
    Thread(target=launch, args=(run, summary.get("mode", "offline"),
                                summary.get("topic", ""), False), daemon=True).start()


def revise_run(run, stage, instruction, cascade, budget_preset=None):
    if budget_preset is not None and budget_preset not in BUDGET_PRESETS:
        raise ValueError("未知预算档位")
    add_supplement(run, instruction, stage)
    if budget_preset:
        brief = read_json(run / "brief.json", {}) or {}
        brief["budget_preset"] = budget_preset
        dump(run / "brief.json", brief)
    stamp = datetime.now(timezone.utc).strftime("rev_%Y%m%d-%H%M%S-%f")
    snapshot = run / "history" / f"{stamp}_{stage}"
    snapshot.mkdir(parents=True, exist_ok=True)
    for relative in STAGE_ARTIFACTS[stage]:
        source = run / relative
        if local_file(source):
            target = snapshot / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
    revisions = read_json(run / "revisions.json", []) or []
    revisions.append({"ts": datetime.now(timezone.utc).isoformat(), "stage": stage,
                      "instruction": instruction, "cascade": cascade,
                      "budget_preset": budget_preset,
                      "snapshot": snapshot.relative_to(run).as_posix()})
    dump(run / "revisions.json", revisions)
    summary = read_json(run / "run_summary.json", {}) or {}
    completed = list(summary.get("completed_stages") or [])
    if cascade:
        target = STAGE_TO_START[stage]
        index = LEGACY_STAGES.index(target)
        completed = [item for item in completed if LEGACY_STAGES.index(item) < index]
        write_resume_plan(run, resume=True, start_from=stage)
    else:
        completed = [item for item in completed if item != STAGE_TO_START[stage]]
        write_resume_plan(run, resume=True, only_stage=stage)
    summary["completed_stages"] = completed
    summary["status"] = "running"
    dump(run / "run_summary.json", summary)
    write_control(run, "running")
    launch_control(run, summary)
    return {"status": "running", "stage": stage, "cascade": cascade,
            "snapshot": snapshot.relative_to(run).as_posix()}


def launch(output, mode, topic, live_arxiv):
    command = [sys.executable, "-m", "sci_agent", "run", "--mode", mode,
               "--reserved-output", "--output", str(output), f"--topic={topic}"]
    if live_arxiv:
        command.append("--live-arxiv")
    plan = read_json(output / "resume_plan.json", {}) or {}
    if plan.get("resume"):
        command.append("--resume")
    if plan.get("start_from"):
        command.extend(["--start-from", str(plan["start_from"])])
    if plan.get("only_stage"):
        command.extend(["--only-stage", str(plan["only_stage"])])
    for literature_input in output.glob("literature_input.*"):
        if local_file(literature_input) and literature_input.suffix.lower() in LITERATURE_SUFFIXES:
            command.extend(["--literature-file", str(literature_input)])
            break
    settings = load_settings()
    env = os.environ.copy()
    for key, env_name in (("api_key", "API_KEY"), ("api_base_url", "API_BASE_URL"),
                          ("model_name", "MODEL_NAME"),
                          ("vision_model_name", "VISION_MODEL_NAME"),
                          ("vision_api_base_url", "VISION_API_BASE_URL")):
        if settings.get(key):
            env[env_name] = str(settings[key])
    try:
        with (output / "console.log").open("wb") as log:
            result = subprocess.run(command, cwd=Path(__file__).resolve().parent.parent,
                                    stdout=log, stderr=subprocess.STDOUT, check=False, env=env)
        summary = read_json(output / "run_summary.json", {})
        if not isinstance(summary, dict) or summary.get("status") not in {
            "complete", "failed", "degraded", "needs_revision", "paused", "cancelled"
        }:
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
            if route == "/api/settings":
                return self.reply(200, masked_settings())
            if route == "/api/presets":
                return self.reply(200, PRESET_CONFIGS)
            parts = route.strip("/").split("/")
            if parts[:2] == ["api", "runs"] and len(parts) in {3, 4, 5}:
                run = run_path(root, parts[2])
                if run is None:
                    return self.reply(404, {"error": "Not found"})
                if len(parts) == 3:
                    return self.reply(200, details(run))
                if parts[3] == "events":
                    after = 0
                    for pair in urlsplit(self.path).query.split("&"):
                        if pair.startswith("after="):
                            try:
                                after = int(pair[6:])
                            except ValueError:
                                after = 0
                    events = read_events(run, after)
                    summary = read_json(run / "run_summary.json", {}) or {}
                    return self.reply(200, {
                        "events": events,
                        "last_seq": events[-1]["seq"] if events else after,
                        "status": summary.get("status", "starting"),
                        "five_stage": summary.get("five_stage", "topic_breakdown"),
                        "progress_pct": summary.get("progress_pct", 0),
                        **spent_usage(run),
                    })
                if parts[3] == "bundle.zip":
                    return self.reply(200, bundle_bytes(run), "application/zip",
                                      f"{run.name}-bundle.zip")
                if parts[3] == "figures" and len(parts) == 5:
                    figure = next((path for path in figure_paths(run) if path.name == parts[4]), None)
                    if figure:
                        return self.reply(200, figure.read_bytes(), "image/png")
                if parts[3] == "download" and parts[4] in DOWNLOADS:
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
            if not 0 < size <= 262144:
                return self.reply(400, {"error": "Expected a request body of at most 262144 bytes"})
            body = self.rfile.read(size)
            if (not self.trusted_host() or
                    self.headers.get("Origin") not in {None, f"http://{self.headers.get('Host')}"}):
                return self.reply(403, {"error": "The run endpoint accepts local requests only"})
            if self.headers.get_content_type() != "application/json":
                return self.reply(415, {"error": "Expected JSON"})
            route = unquote(urlsplit(self.path).path)
            if route in {"/api/settings", "/api/settings/test"}:
                return self.handle_settings(route, body)
            if route.startswith("/api/runs/"):
                parts = route.strip("/").split("/")
                if len(parts) == 4:
                    return self.handle_run_action(parts[2], parts[3], body)
                return self.reply(404, {"error": "Not found"})
            if route != "/api/runs":
                return self.reply(404, {"error": "Not found"})
            return self.handle_create(body)

        def handle_settings(self, route, body):
            try:
                request = json.loads(body)
            except ValueError:
                return self.reply(400, {"error": "Invalid JSON"})
            if not isinstance(request, dict):
                return self.reply(400, {"error": "Expected an object"})
            if route == "/api/settings":
                save_settings(request)
                return self.reply(200, masked_settings())
            settings = load_settings()
            key = settings.get("api_key")
            if not key:
                return self.reply(400, {"error": "尚未配置 API Key"})
            base = settings.get("api_base_url") or "https://api.deepseek.com/v1"
            model = settings.get("model_name") or "deepseek-chat"
            started = datetime.now(timezone.utc)
            payload = {"model": model, "max_tokens": 1,
                       "messages": [{"role": "user", "content": "ping"}]}
            try:
                request_obj = Request(base.rstrip("/") + "/chat/completions",
                                      data=json.dumps(payload).encode("utf-8"),
                                      headers={"Authorization": f"Bearer {key}",
                                               "Content-Type": "application/json"})
                with urlopen(request_obj, timeout=15) as response:
                    json.load(response)
                elapsed = (datetime.now(timezone.utc) - started).total_seconds()
                return self.reply(200, {"status": "ok", "elapsed_sec": round(elapsed, 2)})
            except HTTPError as exc:
                return self.reply(200, {"status": "failed", "error": f"HTTP {exc.code}"})
            except (URLError, TimeoutError, ValueError, OSError) as exc:
                return self.reply(200, {"status": "failed", "error": str(exc)[:200]})

        def handle_run_action(self, run_id, action, body):
            run = run_path(root, run_id)
            if run is None:
                return self.reply(404, {"error": "Not found"})
            try:
                request = json.loads(body)
            except ValueError:
                return self.reply(400, {"error": "Invalid JSON"})
            if not isinstance(request, dict):
                return self.reply(400, {"error": "Expected an object"})
            summary = read_json(run / "run_summary.json", {}) or {}
            if action == "pause":
                write_control(run, "pause_requested")
                return self.reply(202, {"status": "pause_requested"})
            if action == "supplement":
                note = str(request.get("note", "")).strip()
                if not note:
                    return self.reply(400, {"error": "补充要求不能为空"})
                entry = add_supplement(run, note, str(request.get("stage", "")))
                return self.reply(202, {"supplement": entry})
            if action == "resume":
                write_control(run, "running")
                write_resume_plan(run, resume=True)
                launch_control(run, summary)
                return self.reply(202, {"status": "running"})
            if action == "revise":
                stage = request.get("stage")
                if stage not in STAGE_ARTIFACTS:
                    return self.reply(400, {"error": "未知五阶段"})
                instruction = str(request.get("instruction", "")).strip()
                if not instruction:
                    return self.reply(400, {"error": "修改意见不能为空"})
                try:
                    result = revise_run(run, stage, instruction,
                                        bool(request.get("cascade", True)),
                                        request.get("budget_preset"))
                except ValueError as exc:
                    return self.reply(400, {"error": str(exc)})
                return self.reply(202, result)
            return self.reply(404, {"error": "Not found"})

        def handle_create(self, body):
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
            brief_request = request.get("brief") if isinstance(request.get("brief"), dict) else {}
            raw_sources = brief_request.get("literature_sources")
            if raw_sources is None:
                sources = list(LITERATURE_SOURCES)
            elif isinstance(raw_sources, list) and all(isinstance(item, str) for item in raw_sources):
                sources = [item for item in raw_sources if item in LITERATURE_SOURCES]
                if not sources:
                    sources = list(LITERATURE_SOURCES)
            else:
                return self.reply(400, {"error": "文献源必须是字符串数组"})
            if mode == "offline":
                sources = ["arxiv"] if live_arxiv else []
            language = brief_request.get("language")
            if language not in {"zh", "en"}:
                language = "zh" if contains_cjk(topic) else "en"
            try:
                hyperparams = validate_hyperparams(brief_request)
            except ValueError as exc:
                return self.reply(400, {"error": str(exc)})
            preset_name = brief_request.get("budget_preset", "standard")
            if preset_name not in BUDGET_PRESETS:
                return self.reply(400, {"error": "未知预算档位"})
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            output = root / f"{mode}-{stamp}-{uuid4().hex[:8]}"
            output.mkdir()
            (output / "console.log").touch()
            brief = {"topic": topic,
                     "agent_axis": brief_request.get("agent_axis", "auto"),
                     "language": language,
                     "literature_sources": sources,
                     "extra_requirements": brief_request.get("extra_requirements", ""),
                     "budget_preset": preset_name,
                     "compile_pdf": bool(brief_request.get("compile_pdf", False)),
                     "supplements": [],
                     **hyperparams}
            (output / "brief.json").write_text(
                json.dumps(brief, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if hyperparams.get("stage_budgets"):
                write_json(output / "stage_budgets.json", hyperparams["stage_budgets"])
            literature_content = brief_request.get("literature_content")
            if literature_content:
                text = (literature_content if isinstance(literature_content, str)
                        else json.dumps(literature_content, ensure_ascii=False))
                suffix = str(brief_request.get("literature_name") or ".json").lower()
                suffix = Path(suffix).suffix
                if suffix not in LITERATURE_SUFFIXES:
                    suffix = ".json"
                (output / f"literature_input{suffix}").write_text(text, encoding="utf-8")
            Thread(target=launch, args=(output, mode, topic, live_arxiv), daemon=True).start()
            return self.reply(202, {"id": output.name})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>JiuwenSwarm · 自动科研实验台 | 科研控制台</title>
<style>
:root {
  color-scheme: light;
  --background: #f8fafc;
  --surface: #ffffff;
  --ink: #0f172a;
  --muted: #475569;
  --line: #e2e8f0;
  --accent: #0f766e;
  --accent-dark: #115e59;
  --wash: #f0fdfa;
  --wash-neutral: #f1f5f9;
  --error: #b91c1c;
  --warn: #b45309;
  --mono: "JetBrains Mono", "Cascadia Code", Consolas, monospace;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--background);
  color: var(--ink);
  font: 14px/1.6 "Segoe UI", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
}
main { max-width: 1380px; margin: 0 auto; padding: 18px clamp(16px, 3vw, 32px) 56px; }
h1, h2, h3, p { margin: 0; }
h1 { font-size: 20px; font-weight: 700; letter-spacing: -0.02em; }
h2 { font-size: 17px; font-weight: 700; letter-spacing: -0.01em; color: var(--ink); }
h3 { font-size: 14px; font-weight: 700; color: var(--ink); }
a { color: var(--accent-dark); text-underline-offset: 3px; }
header.topbar {
  display: flex; justify-content: space-between; align-items: center; gap: 14px; flex-wrap: wrap;
  padding: 12px 16px; background: var(--surface); border: 1px solid var(--line); border-radius: 12px;
  margin-bottom: 14px;
}
.brand-block { display: flex; align-items: center; gap: 10px; }
.brand-dot { width: 10px; height: 10px; border-radius: 3px; background: var(--accent); flex-shrink: 0; }
.brand-sub { font-size: 12px; color: var(--muted); font-family: var(--mono); }
.toolbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.history { display: flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 600; color: var(--muted); }
#history { width: clamp(180px, 24vw, 300px); min-height: 36px; font-weight: 500; color: var(--ink); }
.kpi-strip {
  display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px;
}
.kpi-card {
  background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px;
  display: grid; gap: 4px;
}
.kpi-label { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }
.kpi-value { font-size: 20px; font-weight: 700; font-family: var(--mono); color: var(--ink); line-height: 1.25; }
.kpi-sub { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
.workbench-panel {
  background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 16px 18px;
  margin-bottom: 14px;
}
form {
  display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); align-items: end; gap: 12px 14px;
}
.span-2 { grid-column: span 2; }
.span-full, .topic { grid-column: 1 / -1; }
label { display: grid; gap: 5px; font-size: 12px; font-weight: 650; color: var(--muted); }
input, select, textarea, button { color: var(--ink); font: inherit; }
input:not([type=checkbox]), select, textarea {
  min-width: 0; min-height: 36px; border: 1px solid var(--line); background: var(--surface);
  border-radius: 7px; padding: 6px 10px; font-size: 13px;
}
textarea { min-height: 64px; resize: vertical; }
button, .btn {
  display: inline-flex; align-items: center; justify-content: center; gap: 6px;
  min-height: 36px; padding: 6px 13px; border-radius: 7px; border: 1px solid var(--line);
  background: var(--surface); color: var(--ink); font-size: 13px; font-weight: 600; cursor: pointer;
  transition: background .15s, border-color .15s;
}
button:hover { background: var(--wash-neutral); border-color: #cbd5e1; }
.primary {
  background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 650; padding-inline: 18px;
}
.primary:hover { background: var(--accent-dark); border-color: var(--accent-dark); }
.primary:disabled { opacity: .65; cursor: wait; }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.check { display: flex; align-items: center; gap: 7px; width: fit-content; color: var(--ink); font-weight: 500; font-size: 13px; }
input[type=checkbox] { margin: 0; accent-color: var(--accent); }
.source-options {
  grid-column: 1 / -1; display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px;
  border: 1px dashed var(--line); border-radius: 8px; padding: 8px 12px; background: var(--background);
}
.source-options legend { padding: 0 6px; font-size: 12px; font-weight: 650; color: var(--muted); }
.source-options.disabled { opacity: .55; }
.source-badge { display: inline-block; padding: 1px 7px; border-radius: 999px; font-size: 11px; font-weight: 700; white-space: nowrap; }
.source-badge.arxiv { background: #fef2f2; color: #991b1b; }
.source-badge.openalex_intl { background: #eff6ff; color: #1d4ed8; }
.source-badge.openalex_zh { background: #f5f3ff; color: #6d28d9; }
.source-badge.file { background: #f1f5f9; color: #475569; }
.source-badge.offline_fixture, .source-badge.offline_zh { background: var(--wash); color: var(--accent-dark); }
.use-tag { font-size: 12px; color: var(--accent-dark); }
.status-banner {
  display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;
  padding: 8px 14px; border-radius: 8px; background: var(--wash-neutral); border: 1px solid var(--line);
  margin-bottom: 12px; font-size: 13px;
}
.status { color: var(--ink); font-weight: 600; overflow-wrap: anywhere; }
.status[data-state=failed] { color: var(--error); }
nav {
  display: flex; gap: 6px; border-bottom: 1px solid var(--line); overflow-x: auto; margin-bottom: 16px;
}
nav button {
  border: 0; border-bottom: 2px solid transparent; border-radius: 0; background: transparent;
  color: var(--muted); font-size: 13px; font-weight: 650; padding: 10px 12px; min-height: auto; white-space: nowrap;
}
nav button:hover { background: transparent; color: var(--ink); }
nav button[aria-selected=true] { color: var(--accent-dark); border-color: var(--accent); }
[hidden] { display: none !important; }
.card {
  min-width: 0; border: 1px solid var(--line); border-radius: 10px; background: var(--surface);
  padding: 16px 18px;
}
.stack { display: grid; gap: 14px; }
.heading { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.muted, small, figcaption { color: var(--muted); }
.source { font-size: 12px; font-family: var(--mono); }
.papers { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.papers h3 { margin-bottom: 4px; }
.papers details { margin-top: 10px; }
summary { cursor: pointer; font-weight: 650; color: var(--accent-dark); font-size: 13px; }
.record { margin: 0; overflow-wrap: anywhere; font-size: 13px; }
.record dt { margin-top: 10px; font-weight: 700; color: var(--ink); }
.record dd { margin: 2px 0 0; }
.record .record dt { margin-top: 5px; color: var(--muted); }
.record p { white-space: pre-wrap; }
.record ul { margin: 4px 0; padding-left: 18px; }
.record li + li { margin-top: 5px; }
.split { display: grid; grid-template-columns: minmax(0, 1.35fr) minmax(0, 1fr); gap: 14px; align-items: start; }
.controls { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.controls a { font-size: 13px; font-weight: 650; }
.results { display: grid; gap: 12px; }
.table-scroll { overflow: auto; }
table { border-collapse: collapse; width: 100%; font-size: 13px; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 6px 9px; border: 1px solid var(--line); }
th { background: var(--wash-neutral); font-weight: 650; }
pre {
  margin: 8px 0 0; max-height: 440px; padding: 12px; overflow: auto; border-radius: 7px;
  background: #0f172a; color: #e2e8f0; font: 12px/1.55 var(--mono);
}
.stage-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.branch { list-style: none; padding-left: 12px; border-left: 2px solid var(--line); margin: 8px 0 0; }
.branch button {
  display: flex; gap: 6px; align-items: center; margin: 5px 0; padding: 4px 8px; min-height: 28px;
  font-size: 12px; font-family: var(--mono); width: 100%; justify-content: space-between;
}
.branch button[aria-pressed="true"] { border-color: var(--accent); background: var(--wash); color: var(--accent-dark); }
.badge { border-radius: 999px; background: var(--wash-neutral); padding: 1px 7px; font-size: 11px; font-weight: 700; }
.badge.buggy { background: #fef2f2; color: var(--error); }
.badge.ok { background: var(--wash); color: var(--accent-dark); }
.badge.stage-winner { background: #dbeafe; color: #1d4ed8; }
.badge.champion { background: #fef3c7; color: #92400e; }
.branch button.is-stage-winner { border-color: #93c5fd; background: #eff6ff; }
.branch button.is-champion { border-color: #fcd34d; background: #fffbeb; }
.addition { color: #86efac; }
.removal { color: #fca5a5; }
figure { margin: 0; }
figure img { display: block; width: 100%; border-radius: 6px; background: #fff; border: 1px solid var(--line); }
figcaption { font-size: 12px; margin-top: 6px; }
article { display: grid; gap: 12px; overflow-wrap: anywhere; }
article h2 { margin: 10px 0 4px; }
article h3 { font-size: 16px; margin-top: 6px; }
article p { white-space: pre-line; }
.stages { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
.stages span {
  padding: 7px 10px; border: 1px solid var(--line); border-radius: 8px; cursor: pointer;
  font-size: 12px; font-weight: 650; text-align: center; background: var(--background); color: var(--muted);
}
.stages span.active { background: var(--accent); border-color: var(--accent); color: #fff; }
.stages span.done { background: var(--wash); border-color: #99f6e4; color: var(--accent-dark); }
.stages span.paused { border-color: var(--warn); color: var(--warn); }
#run-progress { width: 100%; height: 6px; accent-color: var(--accent); }
.hitl-bar { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--line); }
.log {
  max-height: 240px; overflow: auto; display: flex; flex-direction: column; gap: 6px;
  background: #0f172a; color: #cbd5e1; padding: 10px 12px; border-radius: 8px; font: 12px/1.5 var(--mono);
  margin-top: 8px;
}
.log .event { border-left: 3px solid #334155; padding: 3px 8px; white-space: pre-wrap; }
.log .event.thinking { border-color: #818cf8; }
.log .event.action { border-color: #2dd4bf; }
.log .event.error { border-color: #f87171; color: #fecaca; }
.log .event.paused { border-color: #fbbf24; }
.bfts-visual-card { display: grid; gap: 10px; }
.bfts-visual-card img { max-height: 380px; width: auto; max-width: 100%; margin: 0 auto; }
@media (max-width: 980px) {
  .kpi-strip, .stage-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  form { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .stages { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 720px) {
  .split, .papers, .kpi-strip, .stage-grid, form { grid-template-columns: 1fr; }
}
@media print {
  @page { size: A4; margin: 20mm; }
  header, nav, .kpi-strip, #launch-workbench, #status-bar, #live-control, #terminal-box,
  #downloads, #pdf-area, #print-paper, #figures, #stages-panel, #review-panel, #experiments,
  #ideation, #paper > .heading, #pdf-status { display: none !important; }
  body { background: #fff; color: #000; }
  main { max-width: none; margin: 0; padding: 0; }
  #paper { display: block !important; }
  #manuscript {
    display: block;
    border: none;
    box-shadow: none;
    padding: 0;
    background: #fff;
    color: #000;
    font-family: "Songti SC", "SimSun", "Source Han Serif SC", "Microsoft YaHei",
                 "Times New Roman", Georgia, serif;
    font-size: 11.5pt;
    line-height: 1.75;
    text-align: justify;
  }
  #manuscript h1 { text-align: center; font-size: 22pt; line-height: 1.35; margin: 0 0 20pt; }
  #manuscript h2 { font-size: 15pt; margin: 18pt 0 8pt; page-break-after: avoid; }
  #manuscript h3 { font-size: 12.5pt; margin: 12pt 0 6pt; page-break-after: avoid; }
  #manuscript p { orphans: 3; widows: 3; }
  #manuscript table {
    width: 100%;
    border-collapse: collapse;
    margin: 10pt 0;
    break-inside: avoid;
    page-break-inside: avoid;
    font-size: 10.5pt;
  }
  #manuscript th, #manuscript td {
    border: none;
    border-top: 0.6pt solid #000;
    border-bottom: 0.6pt solid #000;
    padding: 4pt 6pt;
    text-align: left;
  }
  #manuscript thead th { border-bottom: 1.2pt solid #000; }
  #manuscript figure, #manuscript img { break-inside: avoid; page-break-inside: avoid; }
  #manuscript img { max-width: 100%; height: auto; }
  #manuscript figcaption { font-size: 10pt; text-align: center; color: #000; }
}
.pdf-frame { width: 100%; min-height: 520px; border: 1px solid var(--line); }
.scope { padding: 1px 8px; border-radius: 999px; font-size: 12px; }
.scope.full { background: #e3f4e6; color: #1c6b32; }
.scope.abstract { background: #ececec; color: #555; }
.zoomable { max-width: 100%; cursor: zoom-in; }
.hp-box { grid-column: 1 / -1; border: 1px solid var(--line); border-radius: 6px; padding: 10px 12px; background: var(--wash); }
.hp-box summary { cursor: pointer; font-weight: 600; color: var(--accent-dark); }
.hp-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin-top: 10px; }
.hp-table { width: 100%; border-collapse: collapse; margin-top: 10px; background: var(--surface); font-size: 13px; }
.hp-table th, .hp-table td { border: 1px solid var(--line); padding: 6px 8px; text-align: left; }
.hp-table input[type="number"] { width: 72px; padding: 4px 6px; }
.hp-bar { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin-top: 8px; font-size: 13px; }
.hp-chip { display: inline-block; padding: 2px 8px; border-radius: 999px; background: var(--surface); border: 1px solid var(--line); }
</style>
</head>
<body>
<main>
  <header class="topbar">
    <div class="brand-block">
      <span class="brand-dot" aria-hidden="true"></span>
      <div>
        <h1>JiuwenSwarm · 自动科研实验台 <span class="brand-sub">科研控制台 · Progressive BFTS</span></h1>
      </div>
    </div>
    <div class="toolbar">
      <label class="history">实验批次 <select id="history"><option value="">暂无运行记录</option></select></label>
      <button id="toggle-launch" type="button" class="primary">+ 新建实验</button>
      <button id="bundle-run" type="button">导出 ZIP</button>
      <button id="settings-open" type="button">API 与模型设置</button>
    </div>
  </header>

  <section id="settings-panel" class="workbench-panel" hidden>
    <div class="heading" style="margin-bottom:10px"><h3>模型与 API 配置</h3><span id="settings-result" class="muted source"></span></div>
    <div class="controls">
      <input id="settings-key" placeholder="API Key（留空保留已存）" style="min-width:220px">
      <input id="settings-base" placeholder="Base URL（如 https://api.deepseek.com/v1）" style="min-width:260px">
      <input id="settings-model" placeholder="Model Name（如 deepseek-chat）" style="min-width:180px">
      <button id="settings-save" type="button" class="primary">保存配置</button>
      <button id="settings-test" type="button">测试连通性</button>
    </div>
  </section>

  <section id="launch-workbench" class="workbench-panel">
    <div class="heading" style="margin-bottom:12px">
      <h2>新建科研实验配置</h2>
      <span class="muted source">所有超参数均带默认值，可按实验需求直接调整</span>
    </div>
    <form id="run">
      <label class="topic">研究主题 / 科学问题
        <input id="topic" required maxlength="1000" placeholder="例如：长程大模型智能体的自适应上下文压缩与记忆调度">
      </label>
      <label>运行模式
        <select id="mode" name="mode">
          <option value="live">真实模型 (Live · 联网检索与实跑)</option>
          <option value="offline">离线演练 (本地模拟测试 · 不消耗 API)</option>
        </select>
      </label>
      <label>写作语言
        <select id="language" name="language">
          <option value="en">英文 ICLR 2025</option>
          <option value="zh">中文学术论文</option>
        </select>
        <span id="language-hint" class="muted"></span>
      </label>
      <label class="span-2">实验规模预设（自动填充下方全部超参数）
        <select id="budget" name="budget_preset">
          <option value="quick">快速验证（9 节点 · 60 次 / 80 万 Token · 90s）</option>
          <option value="standard" selected>标准科研（22 节点 · 120 次 / 200 万 Token · 180s）</option>
          <option value="deep">深度广搜（30 节点 · 220 次 / 450 万 Token · 300s）</option>
        </select>
      </label>
      <details id="hyperparams-box" class="hp-box" open>
        <summary>BFTS 树搜索与实验超参数矩阵（可逐项自定义） · 当前总节点上限：<strong id="bfts-total-nodes">22</strong> 个</summary>
        <table class="hp-table" aria-label="BFTS 四子阶段超参数">
          <thead>
            <tr><th>BFTS 子阶段</th><th>最大扩展步数 (max_steps)</th><th>并行草稿数 (num_drafts)</th><th>最大调试深度 (max_debug_depth)</th></tr>
          </thead>
          <tbody>
            <tr>
              <td>2.1 初始实现 (initial_impl)</td>
              <td><input type="number" id="hp-initial_impl-max_steps" name="bfts_initial_impl_max_steps" min="1" max="30" value="5"></td>
              <td><input type="number" id="hp-initial_impl-num_drafts" name="bfts_initial_impl_num_drafts" min="1" max="10" value="1"></td>
              <td><input type="number" id="hp-initial_impl-max_debug_depth" name="bfts_initial_impl_max_debug_depth" min="0" max="6" value="2"></td>
            </tr>
            <tr>
              <td>2.2 基线调优 (baseline_tuning)</td>
              <td><input type="number" id="hp-baseline_tuning-max_steps" name="bfts_baseline_tuning_max_steps" min="1" max="30" value="5"></td>
              <td><input type="number" id="hp-baseline_tuning-num_drafts" name="bfts_baseline_tuning_num_drafts" min="1" max="10" value="2"></td>
              <td><input type="number" id="hp-baseline_tuning-max_debug_depth" name="bfts_baseline_tuning_max_debug_depth" min="0" max="6" value="2"></td>
            </tr>
            <tr>
              <td>2.3 创新探索 (creative_research)</td>
              <td><input type="number" id="hp-creative_research-max_steps" name="bfts_creative_research_max_steps" min="1" max="30" value="8"></td>
              <td><input type="number" id="hp-creative_research-num_drafts" name="bfts_creative_research_num_drafts" min="1" max="10" value="2"></td>
              <td><input type="number" id="hp-creative_research-max_debug_depth" name="bfts_creative_research_max_debug_depth" min="0" max="6" value="2"></td>
            </tr>
            <tr>
              <td>2.4 消融与绘图 (ablation_and_plotting)</td>
              <td><input type="number" id="hp-ablation_and_plotting-max_steps" name="bfts_ablation_and_plotting_max_steps" min="1" max="30" value="4"></td>
              <td><input type="number" id="hp-ablation_and_plotting-num_drafts" name="bfts_ablation_and_plotting_num_drafts" min="1" max="10" value="1"></td>
              <td><input type="number" id="hp-ablation_and_plotting-max_debug_depth" name="bfts_ablation_and_plotting_max_debug_depth" min="0" max="6" value="2"></td>
            </tr>
          </tbody>
        </table>
        <div class="hp-grid">
          <label>BFTS 节点选择策略
            <select id="hp-selection-policy" name="selection_policy">
              <option value="best_first" selected>最优优先 (Best-First · 默认)</option>
              <option value="ucb_explore">UCB 探索-利用 (防局部早熟)</option>
            </select>
          </label>
          <label>每源文献检索篇数 (8-25)
            <input type="number" id="hp-papers-per-source" name="papers_per_source" min="8" max="25" value="12">
          </label>
          <label>PDF 全文精读篇数 (0-20)
            <input type="number" id="hp-pdf-fulltext-limit" name="pdf_fulltext_limit" min="0" max="20" value="8">
          </label>
          <label>PDF 正文摘录字数 (1000-30000)
            <input type="number" id="hp-pdf-excerpt-chars" name="pdf_excerpt_chars" min="1000" max="30000" step="500" value="8000">
          </label>
          <label>单实验超时秒数 (30-1800)
            <input type="number" id="hp-experiment-timeout" name="experiment_timeout" min="30" max="1800" step="30" value="180">
          </label>
          <label>LLM 调用上限 (10-1000)
            <input type="number" id="hp-max-llm-calls" name="max_llm_calls" min="10" max="1000" step="10" value="120">
          </label>
          <label>Token 总上限 (5万-5000万)
            <input type="number" id="hp-max-total-tokens" name="max_total_tokens" min="50000" max="50000000" step="100000" value="2000000">
          </label>
          <label>可选赛题方向标签（仅作 Prompt 提示）
            <select id="agent-axis" name="agent_axis">
              <option value="auto">自动识别（不强制指定）</option>
              <option value="context_engineering">上下文工程</option>
              <option value="memory_engine">记忆引擎</option>
              <option value="self_evolution">自我演进</option>
            </select>
          </label>
        </div>
        <div class="hp-bar">
          <label class="check"><input type="checkbox" id="hp-review-ensemble-r2" name="review_ensemble_round2" checked> 复审同样启用三视角集成 + 元审稿</label>
          <button id="hp-reset-preset" type="button">按当前预设重置超参数</button>
        </div>
      </details>
      <fieldset class="source-options" id="literature-sources">
        <legend>文献检索来源（Live 模式）</legend>
        <label class="check"><input type="checkbox" id="src-arxiv" checked> arXiv 预印本</label>
        <label class="check"><input type="checkbox" id="src-openalex-intl" checked> OpenAlex 国际学术库</label>
        <label class="check"><input type="checkbox" id="src-openalex-zh" checked> OpenAlex 中文学术库</label>
        <span id="source-hint" class="muted">在线模式将按勾选来源联合检索</span>
      </fieldset>
      <label class="span-2">附加实验约束（可选）
        <textarea id="extra" name="extra_requirements" rows="2"
          placeholder="例如：必须包含特定基线对比、报告多随机种子方差、控制计算复杂度等"></textarea>
      </label>
      <label class="span-2">本地文献导入（.json / .xml / .atom / .bib，可选）
        <input type="file" id="literature-file" accept=".json,.xml,.atom,.bib">
      </label>
      <div class="span-full controls" style="justify-content:space-between">
        <div class="controls">
          <label class="check"><input type="checkbox" id="compile-pdf" name="compile_pdf"> 完成后本地编译 ICLR PDF <span id="latex-hint" class="muted"></span></label>
          <label id="arxiv-option" class="check" hidden><input type="checkbox" id="live-arxiv"> 离线演练时联网检索 arXiv</label>
        </div>
        <div class="controls">
          <span id="launch-error" class="muted source" style="color:var(--error)"></span>
          <button id="start" class="primary" type="submit">启动自动科研流水线</button>
        </div>
      </div>
    </form>
  </section>

  <div id="status-bar" class="status-banner">
    <p id="status" class="status" role="status">正在加载运行记录…</p>
    <span id="run-stats" class="muted source"></span>
  </div>

  <section id="kpi-strip" class="kpi-strip" aria-label="科研实验核心指标">
    <div class="kpi-card"><span class="kpi-label">多源文献与精读</span><span id="kpi-lit" class="kpi-value">—</span><span id="kpi-lit-sub" class="kpi-sub">等待加载</span></div>
    <div class="kpi-card"><span class="kpi-label">BFTS 实验树搜索</span><span id="kpi-bfts" class="kpi-value">—</span><span id="kpi-bfts-sub" class="kpi-sub">等待加载</span></div>
    <div class="kpi-card"><span class="kpi-label">论文与图表交付</span><span id="kpi-paper" class="kpi-value">—</span><span id="kpi-paper-sub" class="kpi-sub">等待加载</span></div>
    <div class="kpi-card"><span class="kpi-label">多视角同行评审</span><span id="kpi-review" class="kpi-value">—</span><span id="kpi-review-sub" class="kpi-sub">等待加载</span></div>
  </section>

  <section class="card" id="live-control" style="margin-bottom:14px">
    <div class="stages" id="five-stages">
      <span data-stage="topic_breakdown" title="点击切换到「文献调研与选题」视图">① 选题与假说</span>
      <span data-stage="literature" title="点击切换到「文献调研与选题」视图">② 文献调研与精读</span>
      <span data-stage="method" title="点击切换到「BFTS 树搜索实验」视图">③ 方法设计与 BFTS 实验</span>
      <span data-stage="analysis" title="点击切换到「论文全文与图表」视图">④ 实验分析与图表</span>
      <span data-stage="writing" title="点击切换到「多视角审稿与修订」视图">⑤ 论文撰写与审稿</span>
    </div>
    <progress id="run-progress" max="100" value="0"></progress>
    <details id="hitl-details" class="hitl-bar">
      <summary>运行控制与定向修订（仅运行中可暂停/追加；已完成可定向重跑某阶段）</summary>
      <div class="controls" style="margin-top:8px">
        <button id="pause-run" type="button">暂停任务</button>
        <input id="supplement-note" placeholder="输入补充要求或修订意见…" style="min-width:240px">
        <button id="supplement-run" type="button">追加要求</button>
        <button id="resume-run" type="button">继续生成</button>
        <select id="revise-stage" aria-label="选择修订阶段">
          <option value="topic_breakdown">修订阶段：① 选题与假说</option>
          <option value="literature">修订阶段：② 文献调研</option>
          <option value="method" selected>修订阶段：③ 方法与实验</option>
          <option value="analysis">修订阶段：④ 结果分析</option>
          <option value="writing">修订阶段：⑤ 论文与审稿</option>
        </select>
        <button id="revise-submit" type="button">按意见重跑所选阶段</button>
        <button id="continue-failed" type="button" hidden>从失败阶段续跑</button>
        <select id="continue-budget" hidden>
          <option value="">沿用当前预设</option>
          <option value="quick">快速预设</option>
          <option value="standard">标准预设</option>
          <option value="deep">深度预设</option>
        </select>
      </div>
      <p id="hitl-feedback" class="muted source" style="margin-top:6px"></p>
    </details>
  </section>

  <details id="terminal-box" class="card" style="margin-bottom:14px">
    <summary>AI 实时推理与实验执行终端（点击展开日志）</summary>
    <div id="ai-log" class="log"></div>
  </details>

  <nav role="tablist" aria-label="科研产物阶段">
    <button id="ideation-tab" role="tab" aria-controls="ideation" aria-selected="true">① 文献调研与选题</button>
    <button id="experiments-tab" role="tab" aria-controls="experiments" aria-selected="false" tabindex="-1">② BFTS 树搜索实验</button>
    <button id="paper-tab" role="tab" aria-controls="paper" aria-selected="false" tabindex="-1">③ 论文全文与图表</button>
    <button id="review-tab" role="tab" aria-controls="review-panel" aria-selected="false" tabindex="-1">④ 多视角审稿与修订</button>
    <button id="stages-tab" role="tab" aria-controls="stages-panel" aria-selected="false" tabindex="-1">⑤ 结构化产物索引</button>
  </nav>
  <section id="ideation" class="stack" role="tabpanel" aria-labelledby="ideation-tab" tabindex="0">
    <div class="split">
      <div class="card"><h2>最终选定研究方案</h2><div id="idea-content"></div></div>
      <div class="card"><h2>候选方案评估排名</h2><div id="candidates"></div></div>
    </div>
    <div class="heading"><h2>多源检索与精读文献</h2><p id="source" class="muted source"></p></div>
    <div id="query-rounds"></div>
    <div id="paper-list" class="papers"><p class="muted">启动一次运行后，这里将展示检索到的文献。</p></div>
  </section>
  <section id="experiments" class="stack" role="tabpanel" aria-labelledby="experiments-tab" tabindex="0" hidden>
    <div class="heading"><h2>四阶段渐进式 BFTS 实验进化树</h2><p id="champion" class="source muted"></p></div>
    <div id="bfts-config-summary" class="hp-bar muted"></div>
    <div id="bfts-tree-visual" class="card bfts-visual-card" hidden></div>
    <div id="stage-tree" class="stage-grid"></div>
    <div class="split">
      <div class="card">
        <div id="node-details"></div>
      </div>
      <div class="card results" id="results"></div>
    </div>
  </section>
  <section id="paper" class="stack" role="tabpanel" aria-labelledby="paper-tab" tabindex="0" hidden>
    <div class="heading"><h2>最终论文全文</h2><div id="downloads" class="controls"></div></div>
    <p id="pdf-status" class="muted"></p>
    <div id="pdf-area"></div>
    <button id="print-paper" type="button">打印 / 另存为 PDF</button>
    <div id="figures" class="papers"></div>
    <article id="manuscript" class="card"></article>
  </section>
  <section id="review-panel" class="stack" role="tabpanel" aria-labelledby="review-tab" tabindex="0" hidden>
    <div class="card"><h2>审稿评分对比</h2><div id="review-scores"></div></div>
    <div class="split">
      <div class="card"><h3>三视角初审与元审稿</h3><div id="review-v1"></div></div>
      <div class="card"><h3>修订后独立复审</h3><div id="review-v2"></div></div>
    </div>
    <div class="card"><h3>修订前后差异 (Diff)</h3><div id="revision"></div></div>
  </section>
  <section id="stages-panel" class="stack" role="tabpanel" aria-labelledby="stages-tab" tabindex="0" hidden>
    <div class="card"><h2>① 选题拆解（topic_breakdown.json）</h2><div id="stage-topic"></div></div>
    <div class="card"><h2>② 文献调研与审查（review.json / filtered.json）</h2><div id="stage-literature"></div></div>
    <div class="card"><h2>③ 方法设计（method_spec.json）</h2><div id="stage-method"></div></div>
    <div class="card"><h2>④ 结果分析（analysis.json）</h2><div id="stage-analysis"></div></div>
    <div class="card"><h2>⑤ 论文 LaTeX 源文件（ICLR 2025）</h2><div id="stage-tex"></div></div>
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
    for (const item of row) {
      const cell = line.insertCell();
      if (item instanceof Node) cell.append(item);
      else cell.textContent = item ?? "—";
    }
  }
  wrapper.append(element);
  return wrapper;
}

const SOURCE_LABELS = {
  arxiv: "arXiv 预印本",
  openalex_intl: "OpenAlex 国际",
  openalex_zh: "OpenAlex 中文",
  file: "本地导入",
  offline_fixture: "离线示例",
  offline_zh: "离线中文",
};
const USE_LABELS = {claim: "论点支撑", compare: "方法对比", baseline: "基线参考", context: "背景铺垫"};
const languageLabel = value => value === "zh" ? "中文" : value === "en" ? "英文" : "—";
const useLabel = value => USE_LABELS[value] || value || "—";

function sourceBadge(source) {
  const key = source || "offline_fixture";
  return node("span", SOURCE_LABELS[key] || key, "source-badge " + key);
}

function scopeBadge(scope) {
  const full = scope === "full_text_excerpt";
  return node("span", full ? "PDF 全文摘录" : "仅摘要", "scope " + (full ? "full" : "abstract"));
}

function paperTitleNode(paper) {
  const title = node("a", paper.title || paper.cite_key || "未命名文献");
  title.href = paper.arxiv_id ? "https://arxiv.org/abs/" + paper.arxiv_id : (paper.url || "#");
  title.target = "_blank";
  title.rel = "noopener noreferrer";
  return title;
}

function literatureSummaryText(data) {
  const summary = data.literature_summary || {};
  const parts = Object.entries(summary.by_source || {})
    .map(([key, value]) => (SOURCE_LABELS[key] || key) + " " + value + " 篇");
  if (summary.accepted) parts.push("审查录用 " + summary.accepted + " 篇");
  return parts.length ? "文献来源分布：" + parts.join(" · ") : "";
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
  const distribution = {};
  for (const paper of papers) {
    const source = paper.source_db || (search && search.source) || "offline_fixture";
    distribution[source] = (distribution[source] || 0) + 1;
  }
  const parts = Object.entries(distribution)
    .map(([key, value]) => (SOURCE_LABELS[key] || key) + " " + value + " 篇");
  byId("source").textContent = parts.length ? "共 " + papers.length + " 篇 · " + parts.join(" · ") : "";
  const list = byId("paper-list");
  list.replaceChildren();
  for (const paper of papers) {
    const card = node("article", undefined, "card");
    const heading = node("h3");
    heading.append(paperTitleNode(paper));
    const metadata = [paper.year, ...(paper.authors ?? []), paper.cite_key].filter(Boolean);
    card.append(heading, node("small", metadata.join(" · ")));
    const facts = node("div", undefined, "controls");
    facts.append(sourceBadge(paper.source_db || (search && search.source)));
    if (paper.venue) facts.append(node("span", paper.venue, "use-tag"));
    if (paper.cited_by_count !== undefined) facts.append(node("span", "被引 " + (paper.cited_by_count || 0)));
    facts.append(node("span", languageLabel(paper.language)));
    facts.append(scopeBadge(paper.reading_scope || "abstract"));
    card.append(facts);
    if (paper.abstract) card.append(collapsible("展开摘要", node("p", paper.abstract)));
    list.append(card);
  }
  if (!papers.length) list.append(message("检索到的文献将显示在这里。"));
}

const stageNames = {
  initial_impl: "2.1 初始基线实现",
  baseline_tuning: "2.2 基线调优搜索",
  creative_research: "2.3 核心创新进化",
  ablation_and_plotting: "2.4 消融实验与出图"
};

function showNode(data) {
  const detail = byId("node-details");
  const nodes = data.tree.nodes ?? [];
  const champion = data.tree.champion?.node_id ?? data.tree.champion;
  if (!nodes.some(item => item.node_id === activeNode)) activeNode = champion ?? nodes.at(-1)?.node_id;
  byId("champion").textContent = champion ? "最终胜出实验节点：" + champion : "";
  const stages = data.tree.stages ?? (nodes.length ? [{id: "legacy", stage_best_node: champion}] : []);
  const stageWinners = data.tree.stage_winners ?? {};
  function branch(group, parent, stageBest) {
    const list = node("ul", undefined, "branch");
    for (const item of group.filter(entry => parent ? entry.parent_id === parent.node_id :
      !group.some(candidate => candidate.node_id === entry.parent_id))) {
      const row = node("li");
      const button = node("button", [item.node_id, item.action].filter(Boolean).join(" "));
      button.type = "button";
      button.dataset.nodeId = item.node_id;
      button.setAttribute("aria-pressed", item.node_id === activeNode);
      const isChampion = item.node_id === champion;
      const isStageWinner = !isChampion && stageBest && item.node_id === stageBest;
      if (isChampion) button.classList.add("is-champion");
      else if (isStageWinner) button.classList.add("is-stage-winner");
      const badgeClass = isChampion ? "badge champion" : isStageWinner ? "badge stage-winner" : "badge " + item.status;
      const metricText = item.primary_metric && item.primary_metric.value != null
        ? " · " + Number(item.primary_metric.value).toFixed(3) : "";
      const label = isChampion ? "★ 冠军" : isStageWinner ? "✓ 胜出" : item.status;
      button.append(node("span", label + metricText, badgeClass));
      button.onclick = () => {
        activeNode = item.node_id;
        showNode(data);
      };
      row.append(button);
      if (group.some(child => child.parent_id === item.node_id)) row.append(branch(group, item, stageBest));
      list.append(row);
    }
    return list;
  }
  byId("stage-tree").replaceChildren(...stages.map(stage => {
    const card = node("section", undefined, "card");
    card.append(node("h3", stageNames[stage.id] ?? "历史运行"));
    const stageBest = stage.stage_best_node || stageWinners[stage.id] || null;
    if (stage.seed) card.append(node("p", "父种子：" + stage.seed, "muted"));
    if (stageBest) card.append(node("p", "本阶段胜出：" + stageBest, "muted"));
    card.append(branch(nodes.filter(item => (item.stage ?? "legacy") === stage.id), null, stageBest));
    return card;
  }));
  const selected = nodes.find(item => item.node_id === activeNode);
  if (!selected) {
    detail.replaceChildren(message("实验运行完成后将在这里展示代码与指标。"));
    return;
  }
  const {node_id, code_path, code_diff, ...metadata} = selected;
  detail.replaceChildren(node("h3", "节点详情：" + node_id), record(metadata));
  if (code_path in data.scripts) {
    detail.append(collapsible("查看 Python 源码", node("pre", data.scripts[code_path])));
  }
  if (code_diff) detail.append(collapsible("查看代码差异 (Diff)", diffBlock(code_diff)));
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
  results.replaceChildren(node("h3", "最终获选实验结果"));
  if (!data.results) results.append(message("实验结果表将显示在这里。"));
  else {
    const {primary_metric, main_table, ablation_table, failure_analysis} = data.results;
    results.append(record({primary_metric}));
    for (const [label, rows] of [["主对比实验结果", main_table], ["消融实验结果", ablation_table]]) {
      if (!rows?.length) continue;
      const keys = [...new Set(rows.flatMap(Object.keys))];
      results.append(node("h3", label), table(keys.map(pretty), rows.map(row => keys.map(key => row[key]))));
    }
    if (failure_analysis) results.append(collapsible("失败分析", record(failure_analysis)));
  }
  const paperFigures = (data.figures || []).filter(filename => filename !== "search_tree.png");
  byId("figures").replaceChildren(...paperFigures.map(filename => {
    const card = node("div", undefined, "card");
    card.append(imageFigure(filename, runUrl, pretty(filename.replace(/\.png$/i, "").replaceAll("-", " "))));
    return card;
  }));
}

function markdownCells(line) {
  return line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map(cell => cell.trim().replaceAll("\\|", "|"));
}

function inlineNodes(text) {
  const fragment = document.createDocumentFragment();
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*|\\cite\{[^}]+\}|\[[^\]]+\]\([^)]+\))/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > last) fragment.append(document.createTextNode(text.slice(last, match.index)));
    const token = match[0];
    if (token.startsWith("`")) fragment.append(node("code", token.slice(1, -1)));
    else if (token.startsWith("**")) fragment.append(node("strong", token.slice(2, -2)));
    else if (token.startsWith("*")) fragment.append(node("em", token.slice(1, -1)));
    else if (token.startsWith("\\cite{")) {
      const keys = token.slice(6, -1).split(/[,;，；]/).map(key => key.trim()).filter(Boolean);
      fragment.append(node("span", "[" + keys.join(", ") + "]", "citation"));
    } else {
      const link = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      const anchor = node("a", link[1]);
      anchor.href = link[2];
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
      fragment.append(anchor);
    }
    last = match.index + token.length;
  }
  if (last < text.length) fragment.append(document.createTextNode(text.slice(last)));
  return fragment;
}

function markdownParagraph(text) {
  const paragraph = node("p");
  paragraph.append(inlineNodes(text));
  return paragraph;
}

function renderMarkdown(container, markdown, data, runUrl) {
  const lines = markdown.replace(/\r\n/g, "\n").split("\n");
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) { index += 1; continue; }
    const heading = line.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      const level = heading[1].length;
      container.append(node(level === 1 ? "h1" : level === 2 ? "h2" : "h3", heading[2]));
      index += 1;
      continue;
    }
    if (line.startsWith("```")) {
      const code = [];
      index += 1;
      while (index < lines.length && !lines[index].startsWith("```")) code.push(lines[index++]);
      index += 1;
      container.append(node("pre", code.join("\n")));
      continue;
    }
    if (/^\s*\|/.test(line)) {
      const block = [];
      while (index < lines.length && /^\s*\|/.test(lines[index])) block.push(lines[index++]);
      if (block.length >= 2) {
        container.append(table(markdownCells(block[0]), block.slice(2).map(markdownCells)));
      }
      continue;
    }
    const figure = line.match(/^!\[([^\]]*)\]\((?:\.\/)?(figures\/)?([^)]+)\)$/);
    if (figure) {
      const filename = figure[3].replace(/^figures\//, "");
      if ((data.figures || []).includes(filename)) {
        container.append(imageFigure(filename, runUrl, figure[1]));
      } else {
        container.append(markdownParagraph(line));
      }
      index += 1;
      continue;
    }
    if (/^\s*[-*+]\s+/.test(line)) {
      const list = node("ul");
      while (index < lines.length && /^\s*[-*+]\s+/.test(lines[index])) {
        const entry = node("li");
        entry.append(inlineNodes(lines[index].replace(/^\s*[-*+]\s+/, "")));
        list.append(entry);
        index += 1;
      }
      container.append(list);
      continue;
    }
    if (line.startsWith("> ")) {
      const quote = node("blockquote");
      quote.append(markdownParagraph(line.slice(2)));
      container.append(quote);
      index += 1;
      continue;
    }
    const paragraph = [];
    while (index < lines.length && lines[index].trim() &&
           !/^(#{1,6}\s|\||!\[|```|> |\s*[-*+]\s)/.test(lines[index])) {
      paragraph.push(lines[index++]);
    }
    container.append(markdownParagraph(paragraph.join(" ")));
  }
}

function showPaper(data, runUrl) {
  byId("downloads").replaceChildren(...data.downloads.map(filename => {
    const link = node("a", "下载 " + filename);
    link.href = runUrl + "/download/" + filename;
    return link;
  }));
  const article = byId("manuscript");
  article.replaceChildren();
  if (!data.paper) article.append(message("最终论文全文将显示在这里。"));
  else renderMarkdown(article, data.paper, data, runUrl);
  const pdfArea = byId("pdf-area");
  pdfArea.replaceChildren();
  if ((data.downloads || []).includes("paper.pdf")) {
    const frame = node("iframe");
    frame.src = runUrl + "/download/paper.pdf";
    frame.className = "pdf-frame";
    frame.title = "论文 PDF 预览";
    pdfArea.append(frame);
  } else {
    const fallback = node("p", "本次未生成 paper.pdf（本机未安装 LaTeX）。可下载 bundle.zip 拖入 Overleaf 编译 ICLR PDF。");
    const bundle = node("a", "下载 bundle.zip");
    bundle.href = runUrl + "/bundle.zip";
    fallback.append(" ", bundle);
    pdfArea.append(fallback);
  }
  const pdfLabels = {compiled: "已编译 PDF", disabled: "未开启 PDF 编译", failed: "PDF 编译失败", tool_unavailable: "缺少 LaTeX 编译工具"};
  byId("pdf-status").textContent = data.pdf_status ? "PDF 状态：" + (pdfLabels[data.pdf_status.status] || data.pdf_status.status) : "";
}

function showReview(data) {
  const {review_v1, review_v2, revision} = data;
  byId("review-v1").replaceChildren(review_v1 ? record(review_v1) : message("等待初审结果…"));
  byId("review-v2").replaceChildren(review_v2 ? record(review_v2) : message("等待独立复审结果…"));
  const dimensions = Object.keys(review_v1?.scores ?? {});
  byId("review-scores").replaceChildren(dimensions.length ? table(
    ["评分维度", "初审均分", "复审分数"],
    dimensions.map(key => [key, review_v1.scores[key], review_v2?.scores?.[key] ?? "待生成"])
  ) : message("等待审稿评分…"));
  byId("revision").replaceChildren(revision?.diff ? diffBlock(revision.diff) :
    message(revision ? "本轮无正文修改。" : "等待修订记录…"));
}

const statusLabels = {starting: "启动中", running: "运行中", complete: "已完成", failed: "失败",
  pruned: "已剪枝", needs_revision: "需修订", degraded: "降级", paused: "已暂停", cancelled: "已取消"};
const LEGACY_TO_FIVE = {ideation: "topic_breakdown", literature: "literature", method: "method",
  experiments: "method", analysis: "analysis", writing: "writing", review: "writing"};

function showStages(data) {
  const json = value => value ? node("pre", JSON.stringify(value, null, 2)) : message("等待该阶段产物…");
  byId("stage-topic").replaceChildren(json(data.topic_breakdown));
  showLiteratureStage(data);
  showMethodStage(data);
  byId("stage-analysis").replaceChildren(json(data.analysis));
  byId("stage-tex").replaceChildren(data.paper_tex ? node("pre", data.paper_tex) : message("等待 LaTeX 导出…"));
}

function showLiteratureStage(data) {
  const container = byId("stage-literature");
  container.replaceChildren();
  const reviews = data.literature_review?.papers ?? [];
  const papers = data.papers ?? [];
  const byKey = new Map(papers.map(paper => [paper.cite_key, paper]));
  container.append(node("p", literatureSummaryText(data) || "等待文献审查…", "source"));
  const rows = (reviews.length ? reviews : papers.map(paper => ({
    ...paper, relevance: "-", use: "-", limitation: "未审查",
  }))).map(item => {
    const paper = { ...item, ...(byKey.get(item.cite_key) ?? {}) };
    return [
      paperTitleNode(paper),
      sourceBadge(paper.source_db),
      paper.venue || "—",
      String(paper.cited_by_count ?? "—"),
      languageLabel(paper.language),
      scopeBadge(paper.reading_scope || "abstract"),
      String(item.relevance ?? "-"),
      useLabel(item.use),
      item.limitation || "—",
    ];
  });
  if (!rows.length) {
    container.append(message("等待文献审查…"));
    return;
  }
  container.append(table(["标题", "来源", "期刊/会议", "被引", "语言", "阅读深度",
                          "相关性", "用途", "局限"], rows));
  if (data.literature_filter) {
    container.append(collapsible("过滤记录 filtered.json", node("pre",
      JSON.stringify(data.literature_filter, null, 2))));
  }
}

function showMethodStage(data) {
  const container = byId("stage-method");
  container.replaceChildren();
  if ((data.figures || []).includes("search_tree.png")) {
    const image = node("img");
    image.src = "/api/runs/" + encodeURIComponent(data.id) + "/figures/search_tree.png";
    image.alt = "BFTS 搜索树";
    image.loading = "lazy";
    image.className = "zoomable";
    image.onclick = () => window.open(image.src, "_blank");
    container.append(collapsible("BFTS 搜索树（点击放大）", image));
  } else {
    container.append(message("等待 search_tree.png…"));
  }
  const spec = data.method_spec;
  if (spec?.steps?.length) {
    container.append(table(["步骤", "操作", "说明", "输入", "输出"], spec.steps.map(step => [
      step.name, step.operation, step.description,
      (step.inputs || []).join(" / "), (step.outputs || []).join(" / ")])));
    if (spec.hyperparameters) container.append(record(spec.hyperparameters));
  } else {
    container.append(message("等待方法规格…"));
  }
  const nodes = data.tree?.nodes ?? [];
  if (nodes.length) {
    container.append(table(["节点", "动作", "状态", "主指标"], nodes.map(item => [
      item.node_id, item.action, item.status,
      item.primary_metric ? item.primary_metric.name + "=" + item.primary_metric.value : "-"])));
    const diffs = nodes.filter(item => item.code_diff).slice(0, 4).map(item =>
      collapsible(item.node_id + " 代码 Diff", diffBlock(item.code_diff)));
    if (diffs.length) container.append(...diffs);
  }
}

let eventSeq = 0;
const stageLabels = {topic_breakdown: "① 选题与假说", literature: "② 文献调研与精读",
  method: "③ 方法设计与 BFTS 实验", analysis: "④ 实验分析与图表", writing: "⑤ 论文撰写与审稿"};
const STAGE_ORDER_UI = ["topic_breakdown", "literature", "method", "analysis", "writing"];

function updatePipelineProgress(status, fiveStage, progressPct, spentCalls, spentTokens) {
  const isDone = status === "complete" || status === "needs_revision";
  const pct = isDone ? 100 : (progressPct || 0);
  byId("run-progress").value = pct;
  const stageText = isDone ? "全流程已完成" : (stageLabels[fiveStage] || fiveStage || "准备中");
  byId("run-stats").textContent = `${stageText} · LLM 调用 ${spentCalls || 0} 次 · Token ${(spentTokens || 0).toLocaleString()} · ${statusLabels[status] || status || ""}`;
  const activeIdx = STAGE_ORDER_UI.indexOf(fiveStage);
  for (const chip of byId("five-stages").children) {
    const idx = STAGE_ORDER_UI.indexOf(chip.dataset.stage);
    chip.classList.toggle("done", isDone || (activeIdx >= 0 && idx >= 0 && idx < activeIdx));
    chip.classList.toggle("active", !isDone && chip.dataset.stage === fiveStage);
    chip.classList.toggle("paused", status === "paused" && chip.dataset.stage === fiveStage);
  }
  byId("pause-run").disabled = status !== "running";
  byId("resume-run").disabled = status !== "paused";
  const hitl = byId("hitl-details");
  if (hitl && (status === "running" || status === "paused")) hitl.open = true;
}

async function postRun(action, payload = {}) {
  if (!activeRun) throw new Error("请先选择一个任务");
  return request("/api/runs/" + encodeURIComponent(activeRun) + "/" + action, {
    method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(payload)});
}

async function pollEvents() {
  if (!activeRun) return;
  try {
    const data = await request("/api/runs/" + encodeURIComponent(activeRun) +
                               "/events?after=" + eventSeq);
    if (data.events && data.events.length) {
      eventSeq = data.last_seq || eventSeq;
      const log = byId("ai-log");
      for (const event of data.events) {
        const detail = typeof event.detail === "string" ? event.detail : JSON.stringify(event.detail);
        log.append(node("div", "[" + event.seq + "] " + event.title + "\n" + detail,
                        "event " + event.kind));
      }
      log.scrollTop = log.scrollHeight;
    }
    updatePipelineProgress(data.status, data.five_stage, data.progress_pct,
                           data.spent_calls, data.spent_tokens);
  } catch (error) { /* transient during restart */ }
}

const hitlMsg = text => { const el = byId("hitl-feedback"); if (el) el.textContent = text; };
byId("pause-run").onclick = () => postRun("pause")
  .then(() => hitlMsg("已发送暂停请求，将在当前步骤结束后暂停。"))
  .catch(error => hitlMsg("操作失败：" + error.message));
byId("supplement-run").onclick = () => {
  const note = byId("supplement-note").value.trim();
  if (!note) { hitlMsg("请先在输入框填写补充要求。"); return; }
  postRun("supplement", {note, stage: ""})
    .then(() => { byId("supplement-note").value = ""; hitlMsg("已追加补充要求，将在后续阶段生效。"); })
    .catch(error => hitlMsg("操作失败：" + error.message));
};
byId("resume-run").onclick = () => postRun("resume")
  .then(() => hitlMsg("已恢复运行…"))
  .catch(error => hitlMsg("操作失败：" + error.message));
byId("revise-submit").onclick = async () => {
  if (!activeRun) return;
  const instruction = byId("supplement-note").value.trim();
  if (!instruction) { hitlMsg("请先在输入框填写修订意见，再点击重跑。"); return; }
  const stage = byId("revise-stage").value;
  try {
    await postRun("revise", {stage, instruction, cascade: true});
    byId("supplement-note").value = "";
    hitlMsg("已提交定向修订，后台正在从所选阶段重新生成…");
    refresh(true);
  } catch (error) { hitlMsg("修订失败：" + error.message); }
};
byId("continue-failed").onclick = async () => {
  if (!activeRun) return;
  const instruction = byId("supplement-note").value.trim() || "调整参数并从失败阶段继续执行";
  const payload = {stage: byId("continue-failed").dataset.stage || "method",
                   instruction, cascade: true};
  const budget = byId("continue-budget").value;
  if (budget) payload.budget_preset = budget;
  try {
    await postRun("revise", payload);
    byId("supplement-note").value = "";
    hitlMsg("已提交续跑，正在从失败阶段继续生成…");
    refresh(true);
  } catch (error) { hitlMsg("续跑失败：" + error.message); }
};
byId("bundle-run").onclick = () => {
  if (activeRun) window.open("/api/runs/" + encodeURIComponent(activeRun) + "/bundle.zip", "_blank");
};
byId("settings-open").onclick = async () => {
  const panel = byId("settings-panel");
  panel.hidden = !panel.hidden;
  if (panel.hidden) return;
  try {
    const data = await request("/api/settings");
    byId("settings-base").value = data.api_base_url || "";
    byId("settings-model").value = data.model_name || "";
    byId("settings-result").textContent = data.has_api_key ?
      "已保存 Key " + data.api_key_hint : "尚未配置 API Key";
  } catch (error) { byId("settings-result").textContent = error.message; }
};
byId("settings-save").onclick = async () => {
  try {
    const data = await request("/api/settings", {method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({api_key: byId("settings-key").value,
                            api_base_url: byId("settings-base").value,
                            model_name: byId("settings-model").value})});
    byId("settings-result").textContent = data.has_api_key ? "已保存" : "已保存（未设置 Key）";
    byId("settings-key").value = "";
  } catch (error) { byId("settings-result").textContent = error.message; }
};
byId("settings-test").onclick = async () => {
  try {
    const data = await request("/api/settings/test", {method: "POST",
      headers: {"Content-Type": "application/json"}, body: "{}"});
    byId("settings-result").textContent = data.status === "ok" ?
      "连通，耗时 " + data.elapsed_sec + "s" : "失败：" + (data.error || "未知");
  } catch (error) { byId("settings-result").textContent = error.message; }
};

const STAGE_TO_TAB = {
  topic_breakdown: "ideation-tab",
  literature: "ideation-tab",
  method: "experiments-tab",
  analysis: "paper-tab",
  writing: "review-tab",
};
for (const chip of byId("five-stages").children) {
  chip.onclick = () => {
    const targetId = STAGE_TO_TAB[chip.dataset.stage];
    const targetTab = targetId ? byId(targetId) : null;
    if (targetTab) setTab(targetTab);
  };
}

let launchToggledManually = false;
byId("toggle-launch").onclick = () => {
  launchToggledManually = true;
  const panel = byId("launch-workbench");
  panel.hidden = !panel.hidden;
};

function updateKpiStrip(data) {
  const papers = data.papers || [];
  const fullTextCount = papers.filter(p => p.reading_scope === "full_text_excerpt").length;
  const acceptedCount = data.literature_summary?.accepted || 0;
  byId("kpi-lit").textContent = `${papers.length} 篇`;
  byId("kpi-lit-sub").textContent = `PDF 全文精读 ${fullTextCount} 篇` + (acceptedCount ? ` · 审查录用 ${acceptedCount} 篇` : "");

  const nodes = data.tree?.nodes || [];
  const okCount = nodes.filter(n => n.status === "ok").length;
  const debugCount = nodes.filter(n => n.action === "debug").length;
  const champion = data.tree?.champion?.node_id ?? data.tree?.champion;
  const metric = data.results?.primary_metric;
  byId("kpi-bfts").textContent = nodes.length ? `${nodes.length} 节点 (${okCount} 成功)` : "—";
  byId("kpi-bfts-sub").textContent = champion
    ? `Champion: ${champion}` + (metric ? ` · ${metric.name}=${Number(metric.value).toFixed(3)}` : "") + (debugCount ? ` · 调试修复 ${debugCount} 次` : "")
    : "等待 BFTS 树搜索执行";

  const figs = data.figures || [];
  const hasPdf = (data.downloads || []).includes("paper.pdf");
  const wordCount = data.paper ? data.paper.trim().split(/\s+/).length : 0;
  byId("kpi-paper").textContent = `${figs.length} 图 · ${hasPdf ? "PDF 已编译" : (data.paper ? "LaTeX/MD" : "待生成")}`;
  byId("kpi-paper-sub").textContent = wordCount ? `正文约 ${wordCount.toLocaleString()} 词` : "等待论文撰写";

  const v1 = data.review_v1?.scores?.Overall;
  const v2 = data.review_v2?.scores?.Overall;
  const dec = data.review_v2?.decision || data.review_v2?.Decision || data.review_v1?.decision || "";
  byId("kpi-review").textContent = v1 != null ? `${Number(v1).toFixed(1)} → ${v2 != null ? Number(v2).toFixed(1) : "—"}` : "—";
  byId("kpi-review-sub").textContent = dec ? `终审结论：${dec}` : "等待三视角同行评审";
}

function render(data, path) {
  const {summary, papers, search, idea} = data;
  if (!launchToggledManually && activeRun) {
    byId("launch-workbench").hidden = true;
  }
  const statusText = [summary.topic || data.id, statusLabels[summary.status] || summary.status || "启动中",
    summary.language === "zh" ? "中文" : "英文", summary.error];
  byId("status").textContent = statusText.filter(Boolean).join(" · ");
  byId("status").dataset.state = summary.status;
  updatePipelineProgress(summary.status, summary.five_stage, summary.progress_pct,
                         data.progress?.spent_calls, data.progress?.spent_tokens);
  updateKpiStrip(data);
  const failing = ["failed", "pruned", "needs_revision", "degraded"].includes(summary.status);
  byId("continue-failed").hidden = !failing;
  byId("continue-budget").hidden = !failing;
  if (failing) byId("hitl-details").open = true;
  byId("continue-failed").dataset.stage = LEGACY_TO_FIVE[summary.failed_stage || summary.stage] || "method";
  showPapers(papers, search);
  const {candidates, ...selected} = idea ?? {};
  byId("idea-content").replaceChildren(idea ? record(selected) : message("等待生成选定方案…"));
  byId("candidates").replaceChildren(...(candidates ?? []).map(item =>
    collapsible(item.title, record(item))));
  byId("query-rounds").replaceChildren(...(search?.rounds?.length ? [
    collapsible("查看文献检索轮次", record({rounds: search.rounds}))
  ] : []));
  showNode(data);
  const treeVis = byId("bfts-tree-visual");
  if ((data.figures || []).includes("search_tree.png")) {
    treeVis.hidden = false;
    treeVis.replaceChildren(
      node("div", "BFTS 四阶段搜索树拓扑可视化（点击图片可新窗口放大）", "muted source"),
      imageFigure("search_tree.png", path, "Progressive 4-Stage Best-First Tree Search (BFTS) 演进拓扑图")
    );
  } else {
    treeVis.hidden = true;
    treeVis.replaceChildren();
  }
  const hpBar = byId("bfts-config-summary");
  if (hpBar) {
    const sb = data.stage_budgets || {};
    const brief = data.brief || {};
    const policy = brief.selection_policy === "ucb_explore" ? "UCB 探索-利用" : "Best-First 最优优先";
    const stageTags = [
      ["initial_impl", "2.1 初始"], ["baseline_tuning", "2.2 基线"],
      ["creative_research", "2.3 创新"], ["ablation_and_plotting", "2.4 消融"],
    ].map(([key, label]) => {
      const cfg = sb[key];
      return cfg ? node("span", `${label}: ${cfg.max_steps}步/${cfg.num_drafts}稿/调试${cfg.max_debug_depth}`, "hp-chip") : null;
    }).filter(Boolean);
    const totalSteps = Object.values(sb).reduce((acc, item) => acc + Number(item?.max_steps || 0), 0);
    hpBar.replaceChildren(
      node("span", `策略: ${policy}`, "hp-chip"),
      ...(totalSteps ? [node("span", `总节点上限: ${totalSteps}`, "hp-chip")] : []),
      ...stageTags
    );
  }
  showResults(data, path);
  showPaper(data, path);
  showReview(data);
  showStages(data);
}

let lastRenderKey = "";
function detailFingerprint(data) {
  const s = data.summary || {};
  return [
    data.id, s.status, s.stage, s.five_stage, s.progress_pct,
    (data.papers || []).length,
    (data.tree?.nodes || []).length,
    (data.figures || []).length,
    (data.paper || "").length,
    Boolean(data.review_v1), Boolean(data.review_v2),
    data.progress?.spent_calls || 0,
  ].join("|");
}

async function refresh(force = false) {
  const sequence = ++requestNumber;
  try {
    const runs = await request("/api/runs");
    if (sequence !== requestNumber) return;
    const prevRun = activeRun;
    if (!runs.some(item => item.id === activeRun)) activeRun = runs[0]?.id ?? "";
    const options = runs.map(item => new Option(item.topic || item.id, item.id));
    const history = byId("history");
    history.replaceChildren(...(options.length ? options : [new Option("暂无运行记录", "")]));
    if (!activeRun) {
      byId("launch-workbench").hidden = false;
      byId("status").textContent = "暂无科研运行记录，请在上方配置实验参数并启动流水线。";
      return;
    }
    if (prevRun && prevRun !== activeRun) {
      eventSeq = 0;
      byId("ai-log").replaceChildren();
      lastRenderKey = "";
    }
    history.value = activeRun;
    const current = runs.find(item => item.id === activeRun);
    const stamp = activeRun + "/" + current.status;
    if (!force && stamp === latestDetail && ["complete", "failed"].includes(current.status)) return;
    const path = "/api/runs/" + encodeURIComponent(activeRun);
    const data = await request(path);
    if (sequence !== requestNumber) return;
    const key = detailFingerprint(data);
    if (force || key !== lastRenderKey) {
      render(data, path);
      lastRenderKey = key;
    }
    latestDetail = data.id + "/" + data.summary.status;
  } catch (error) {
    if (sequence === requestNumber) byId("status").textContent = error.message;
  }
}

byId("history").onchange = () => {
  activeRun = byId("history").value;
  activeNode = "";
  eventSeq = 0;
  lastRenderKey = "";
  byId("ai-log").replaceChildren();
  refresh(true);
  pollEvents();
};
const SOURCE_INPUTS = {arxiv: "src-arxiv", openalex_intl: "src-openalex-intl",
                       openalex_zh: "src-openalex-zh"};
function updateSourceAvailability() {
  const offline = byId("mode").value === "offline";
  for (const id of Object.values(SOURCE_INPUTS)) byId(id).disabled = offline;
  byId("literature-sources").classList.toggle("disabled", offline);
  byId("source-hint").textContent = offline ? "离线模式仅使用内置书目" :
    "在线模式将按勾选来源联合检索";
}
function updateLanguageHint() {
  const chinese = /[\u3400-\u9fff]/.test(byId("topic").value);
  const hint = byId("language-hint");
  if (!chinese) { hint.textContent = ""; return; }
  hint.textContent = byId("language").value === "zh" ? "已使用中文学术模式" :
    "检测到中文主题，建议切换为「中文学术论文」并启用 OpenAlex 中文库";
}
byId("topic").addEventListener("input", updateLanguageHint);
byId("language").addEventListener("change", updateLanguageHint);
byId("mode").onchange = () => {
  byId("arxiv-option").hidden = byId("mode").value === "live";
  updateSourceAvailability();
  updateLanguageHint();
};
const STAGE_KEYS = ["initial_impl", "baseline_tuning", "creative_research", "ablation_and_plotting"];
let PRESETS = {
  quick: {
    max_llm_calls: 60, max_total_tokens: 800000, experiment_timeout: 90,
    papers_per_source: 10, pdf_fulltext_limit: 3, pdf_excerpt_chars: 4000,
    selection_policy: "best_first", review_ensemble_round2: true,
    stage_budgets: {
      initial_impl: {max_steps: 3, num_drafts: 1, max_debug_depth: 1},
      baseline_tuning: {max_steps: 2, num_drafts: 1, max_debug_depth: 1},
      creative_research: {max_steps: 2, num_drafts: 1, max_debug_depth: 1},
      ablation_and_plotting: {max_steps: 2, num_drafts: 1, max_debug_depth: 1},
    },
  },
  standard: {
    max_llm_calls: 120, max_total_tokens: 2000000, experiment_timeout: 180,
    papers_per_source: 12, pdf_fulltext_limit: 8, pdf_excerpt_chars: 8000,
    selection_policy: "best_first", review_ensemble_round2: true,
    stage_budgets: {
      initial_impl: {max_steps: 5, num_drafts: 1, max_debug_depth: 2},
      baseline_tuning: {max_steps: 5, num_drafts: 2, max_debug_depth: 2},
      creative_research: {max_steps: 8, num_drafts: 2, max_debug_depth: 2},
      ablation_and_plotting: {max_steps: 4, num_drafts: 1, max_debug_depth: 2},
    },
  },
  deep: {
    max_llm_calls: 220, max_total_tokens: 4500000, experiment_timeout: 300,
    papers_per_source: 18, pdf_fulltext_limit: 12, pdf_excerpt_chars: 12000,
    selection_policy: "best_first", review_ensemble_round2: true,
    stage_budgets: {
      initial_impl: {max_steps: 6, num_drafts: 2, max_debug_depth: 3},
      baseline_tuning: {max_steps: 8, num_drafts: 3, max_debug_depth: 3},
      creative_research: {max_steps: 10, num_drafts: 4, max_debug_depth: 3},
      ablation_and_plotting: {max_steps: 6, num_drafts: 2, max_debug_depth: 2},
    },
  },
};
function updateTotalNodes() {
  const total = STAGE_KEYS.reduce((sum, key) => sum + (parseInt(byId(`hp-${key}-max_steps`).value, 10) || 0), 0);
  byId("bfts-total-nodes").textContent = String(total);
}
function applyPresetToForm(name) {
  const preset = PRESETS[name] || PRESETS.standard;
  for (const key of STAGE_KEYS) {
    const cfg = preset.stage_budgets[key];
    byId(`hp-${key}-max_steps`).value = cfg.max_steps;
    byId(`hp-${key}-num_drafts`).value = cfg.num_drafts;
    byId(`hp-${key}-max_debug_depth`).value = cfg.max_debug_depth;
  }
  byId("hp-selection-policy").value = preset.selection_policy || "best_first";
  byId("hp-papers-per-source").value = preset.papers_per_source;
  byId("hp-pdf-fulltext-limit").value = preset.pdf_fulltext_limit;
  byId("hp-pdf-excerpt-chars").value = preset.pdf_excerpt_chars;
  byId("hp-experiment-timeout").value = preset.experiment_timeout;
  byId("hp-max-llm-calls").value = preset.max_llm_calls;
  byId("hp-max-total-tokens").value = preset.max_total_tokens;
  byId("hp-review-ensemble-r2").checked = preset.review_ensemble_round2 !== false;
  updateTotalNodes();
}
function collectHyperparams() {
  const num = id => {
    const v = parseInt(byId(id).value, 10);
    return Number.isFinite(v) ? v : undefined;
  };
  const stage_budgets = {};
  for (const key of STAGE_KEYS) {
    stage_budgets[key] = {
      max_steps: num(`hp-${key}-max_steps`),
      num_drafts: num(`hp-${key}-num_drafts`),
      max_debug_depth: num(`hp-${key}-max_debug_depth`),
    };
  }
  return {
    stage_budgets,
    selection_policy: byId("hp-selection-policy").value,
    papers_per_source: num("hp-papers-per-source"),
    pdf_fulltext_limit: num("hp-pdf-fulltext-limit"),
    pdf_excerpt_chars: num("hp-pdf-excerpt-chars"),
    experiment_timeout: num("hp-experiment-timeout"),
    max_llm_calls: num("hp-max-llm-calls"),
    max_total_tokens: num("hp-max-total-tokens"),
    review_ensemble_round2: byId("hp-review-ensemble-r2").checked,
  };
}
byId("budget").addEventListener("change", () => applyPresetToForm(byId("budget").value));
byId("hp-reset-preset").onclick = () => applyPresetToForm(byId("budget").value);
for (const key of STAGE_KEYS) {
  byId(`hp-${key}-max_steps`).addEventListener("input", updateTotalNodes);
}
byId("run").onsubmit = async event => {
  event.preventDefault();
  const button = byId("start");
  const errEl = byId("launch-error");
  if (errEl) errEl.textContent = "";
  const mode = byId("mode").value;
  button.disabled = true;
  try {
    const file = byId("literature-file").files[0];
    const literatureContent = file ? await file.text() : "";
    const literatureSources = Object.entries(SOURCE_INPUTS)
      .filter(([, id]) => byId(id).checked).map(([key]) => key);
    const submission = {
      mode, topic: byId("topic").value,
      live_arxiv: mode === "offline" && byId("live-arxiv").checked,
      brief: {
        agent_axis: byId("agent-axis").value,
        language: byId("language").value,
        literature_sources: literatureSources.length ? literatureSources : undefined,
        extra_requirements: byId("extra").value,
        budget_preset: byId("budget").value,
        compile_pdf: byId("compile-pdf").checked,
        literature_content: literatureContent || undefined,
        literature_name: file ? file.name : undefined,
        ...collectHyperparams(),
      },
    };
    const data = await request("/api/runs", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(submission),
    });
    activeRun = data.id;
    activeNode = "";
    eventSeq = 0;
    lastRenderKey = "";
    latestDetail = "";
    launchToggledManually = false;
    byId("ai-log").replaceChildren();
    byId("terminal-box").open = true;
    byId("launch-workbench").hidden = true;
    setTab(tabs[0]);
    await refresh(true);
    pollEvents();
  } catch (error) {
    if (errEl) errEl.textContent = error.message;
    byId("status").textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
byId("print-paper").onclick = () => window.print();
updateSourceAvailability();
updateLanguageHint();
applyPresetToForm(byId("budget").value);
(async () => {
  try {
    const remotePresets = await request("/api/presets");
    if (remotePresets && remotePresets.standard) {
      PRESETS = remotePresets;
      applyPresetToForm(byId("budget").value);
    }
  } catch (error) { /* keep embedded defaults */ }
  try {
    const data = await request("/api/settings");
    const available = Object.values(data.doctor?.latex_tools || {}).some(Boolean);
    if (!available) {
      byId("compile-pdf").disabled = true;
      byId("latex-hint").textContent = "本机未安装 LaTeX，将导出 TeX/Markdown";
    }
  } catch (error) { /* keep the checkbox enabled when settings are unavailable */ }
})();
refresh(true);
setInterval(() => refresh(), 2500);
setInterval(pollEvents, 800);
</script>
</body>
</html>"""
