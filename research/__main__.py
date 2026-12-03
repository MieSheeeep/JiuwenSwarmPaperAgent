"""Run the offline chain without importing model SDKs or secret settings."""
import argparse
import asyncio
import json

from research.pipeline import run_pipeline


def main():
    parser = argparse.ArgumentParser(description='Traceable offline research artifacts')
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('import-baseline', help='Rescore saved experiments and build a local report')
    command.add_argument('--source', default='output/baseline')
    command.add_argument('--output', default='output/research_v2')
    generate = commands.add_parser('generate', help='End-to-end paper generation')
    generate.add_argument('--study', default='pilot_pruning')
    generate.add_argument('--literature-file', default='tests/fixtures/sample_literature_pack.json')
    generate.add_argument('--output-dir', required=True)
    generate.add_argument('--until', default='export')
    generate.add_argument('--enable-model', action='store_true')
    generate.add_argument('--use-sdk', action='store_true')
    generate.add_argument('--compile-pdf', action='store_true')
    generate.add_argument('--strict-live', action='store_true')
    generate.add_argument('--simulate-failure',
                          choices=('none', 'api', 'sdk', 'all', 'latex'), default='none')
    generate.add_argument('--model')
    generate.add_argument('--max-budget-usd', type=float, default=0.50)
    doctor = commands.add_parser('doctor', help='Probe openjiuwen SDK, model API and pdflatex')
    doctor.add_argument('--model')
    doctor.add_argument('--base-url')
    doctor.add_argument('--skip-api-probe', action='store_true')
    ui = commands.add_parser('ui', help='Local zero-dependency web console')
    ui.add_argument('--port', type=int, default=8080)
    ui.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    if args.command == 'ui':
        from research.ui_server import serve
        serve(port=args.port, open_browser=not args.no_browser)
        return
    if args.command == 'doctor':
        from research.runtime_probe import probe_runtime
        print(json.dumps(probe_runtime(model=args.model, base_url=args.base_url,
                                       do_api_probe=not args.skip_api_probe),
                         ensure_ascii=False, indent=2))
        return
    if args.command == 'generate':
        from research.llm_gateway import GatewayError
        from research.paper_agent import generate
        try:
            result = asyncio.run(generate(study=args.study, literature_file=args.literature_file,
                                          output_dir=args.output_dir, until=args.until,
                                          enable_model=args.enable_model, use_sdk=args.use_sdk,
                                          compile_pdf=args.compile_pdf, strict_live=args.strict_live,
                                          simulate_failure=args.simulate_failure, model=args.model,
                                          max_budget_usd=args.max_budget_usd))
        except GatewayError as error:
            print(json.dumps({'status': 'strict_live_failed', 'error_code': error.code,
                              'detail': str(error)}, ensure_ascii=False, indent=2))
            raise SystemExit(2)
        print(json.dumps({'status': result['status'], 'output': result['output'],
                          'routing_status': result.get('routing_status'),
                          'writer_mode': result.get('writer_mode'),
                          'orchestrator_mode': result.get('orchestrator_mode'),
                          'fallback_reasons': result.get('fallback_reasons', [])},
                         ensure_ascii=False, indent=2))
        raise SystemExit(0 if result['status'] == 'completed' else 1)
    try:
        result = run_pipeline(args.source, args.output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f'Pipeline failed: {error}\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()