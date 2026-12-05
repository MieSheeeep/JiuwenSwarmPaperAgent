import argparse
import importlib.util
import json
import sys
from pathlib import Path


def main():
    from .config import Config

    defaults = Config()
    parser = argparse.ArgumentParser(prog="python -m sci_agent")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="Run one research experiment")
    run.add_argument("--mode", choices=["demo", "live"], default="demo")
    run.add_argument("--topic", default=defaults.topic)
    run.add_argument("--dataset", default=defaults.dataset)
    run.add_argument("--max-rounds", type=int, default=defaults.max_rounds)
    run.add_argument("--timeout", type=int, default=defaults.timeout)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--reserved-output", action="store_true", help=argparse.SUPPRESS)
    web = commands.add_parser("web", help="Open the local research console")
    web.add_argument("--runs-dir", type=Path, default=Path("runs"))
    web.add_argument("--port", type=int, default=8765)
    commands.add_parser("doctor", help="Check dependencies and live configuration")
    args = parser.parse_args()
    if args.command == "doctor":
        modules = {name: importlib.util.find_spec(name) is not None
                   for name in ("numpy", "sklearn", "matplotlib", "pytest")}
        config = Config.from_env()
        print(json.dumps({"python": sys.executable, "dependencies": modules,
                          "live_configured": bool(config.api_key and config.model_name)}, indent=2))
        return 0 if all(modules[name] for name in ("numpy", "sklearn", "matplotlib")) else 1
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

    try:
        config = Config.from_env(topic=args.topic, dataset=args.dataset, mode=args.mode,
                                 max_rounds=args.max_rounds, timeout=args.timeout)
        summary = ResearchOrchestrator(config, args.output).run(reserved=args.reserved_output)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Run failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"output": str(args.output), **summary}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
