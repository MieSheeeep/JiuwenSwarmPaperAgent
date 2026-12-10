import argparse
import importlib
import json
import shutil
import sys
import warnings
from pathlib import Path


def main():
    from .config import Config

    defaults = Config()
    parser = argparse.ArgumentParser(prog="python -m sci_agent")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Run the paper agent for a research topic")
    run.add_argument("--mode", choices=["offline", "live"], default="offline")
    run.add_argument("--topic", required=True)
    literature = run.add_mutually_exclusive_group()
    literature.add_argument("--literature-file", type=Path, help="Read local arXiv Atom XML or paper JSON")
    literature.add_argument("--live-arxiv", action="store_true", help="Query arXiv even in offline mode")
    run.add_argument("--stage-budgets", type=Path, help="JSON overrides keyed by BFTS stage name")
    run.add_argument("--compile-pdf", action="store_true", help="Compile the revised paper using pdflatex and BibTeX")
    run.add_argument("--timeout", type=int, default=defaults.timeout)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--reserved-output", action="store_true", help=argparse.SUPPRESS)
    run.add_argument("--max-llm-calls", type=int, default=None, help="Cap the number of live LLM calls")
    run.add_argument("--max-total-tokens", type=int, default=None, help="Cap cumulative reported tokens")
    run.add_argument("--strict", action="store_true",
                     help="Fail immediately instead of degrading after writing")
    stages = ["topic_breakdown", "literature", "method", "writing", "analysis"]
    run.add_argument("--resume", action="store_true", help="Resume a paused run from disk")
    run.add_argument("--start-from", choices=stages, default=None,
                     help="Re-run from this five-stage point")
    run.add_argument("--only-stage", choices=stages, default=None,
                     help="Re-run only this five-stage point")
    web = commands.add_parser("web", help="Open the local research console")
    web.add_argument("--runs-dir", type=Path, default=Path("runs"))
    web.add_argument("--port", type=int, default=8765)
    commands.add_parser("doctor", help="Check dependencies and live configuration")
    args = parser.parse_args()
    if args.command == "doctor":
        try:
            from .jiuwen_bridge import rail_capabilities
        except (ImportError, OSError):
            rails = {"jiuwen_rails": False,
                     "openjiuwen_sdk": importlib.util.find_spec("openjiuwen") is not None}
        else:
            rails = rail_capabilities()
        modules = {}
        for name in ("numpy", "scipy", "sklearn", "matplotlib", "pytest"):
            try:
                importlib.import_module(name)
            except (ImportError, OSError):
                modules[name] = False
            else:
                modules[name] = True
        extractors = {}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            for name in ("fitz", "pypdf"):
                try:
                    importlib.import_module(name)
                except (ImportError, OSError):
                    extractors[name] = False
                else:
                    extractors[name] = True
        tools = {name: shutil.which(name) is not None
                 for name in ("xelatex", "pdflatex", "bibtex")}
        config = Config.from_env()
        print(json.dumps({"python": sys.executable, "dependencies": modules,
                          "pdf_extractors": extractors, "latex_tools": tools,
                          **rails,
                          "offline_ready": sys.version_info >= (3, 11),
                          "live_configured": bool(config.api_key and config.model_name)}, indent=2))
        return 0 if sys.version_info >= (3, 11) else 1
    if args.command == "web":
        from .web import make_server

        with make_server(args.runs_dir, args.port) as server:
            print(f"Research console at http://127.0.0.1:{server.server_port}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
        return 0
    from .orchestrator import ResearchOrchestrator

    budget = {key: value for key, value in (
        ("max_llm_calls", args.max_llm_calls),
        ("max_total_tokens", args.max_total_tokens),
    ) if value is not None}
    try:
        config = Config.from_env(topic=args.topic, mode=args.mode, timeout=args.timeout,
                                 stage_budgets=args.stage_budgets, compile_pdf=args.compile_pdf,
                                 live_arxiv=args.live_arxiv, literature_file=args.literature_file,
                                 strict=args.strict, **budget)
        summary = ResearchOrchestrator(config, args.output).run(
            reserved=args.reserved_output, resume=args.resume,
            start_from=args.start_from, only_stage=args.only_stage)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Run failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"output": str(args.output), **summary}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
