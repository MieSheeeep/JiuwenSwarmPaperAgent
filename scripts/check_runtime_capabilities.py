"""独立运行时能力探测命令：输出 JSON，不写入任何密钥。

Usage:
    python scripts/check_runtime_capabilities.py [--skip-api-probe]
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.runtime_probe import probe_runtime


def main():
    parser = argparse.ArgumentParser(description='Probe runtime capabilities as JSON')
    parser.add_argument('--model')
    parser.add_argument('--base-url')
    parser.add_argument('--skip-api-probe', action='store_true')
    args = parser.parse_args()
    print(json.dumps(probe_runtime(model=args.model, base_url=args.base_url,
                                   do_api_probe=not args.skip_api_probe),
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()