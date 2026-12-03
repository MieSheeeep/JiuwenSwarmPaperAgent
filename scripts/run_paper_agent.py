"""CLI wrapper for the offline end-to-end paper agent (M1).

Usage:
    python scripts/run_paper_agent.py --study pilot_pruning \
        --literature-file tests/fixtures/sample_literature_pack.json \
        --output-dir output/runs/<run_id>
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.paper_agent import main

if __name__ == '__main__':
    raise SystemExit(main())