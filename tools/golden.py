"""Write the golden snapshots used by tests/test_golden.py.

    python tools/golden.py ID [ID ...]   add these documents (or refresh them)
    python tools/golden.py --all         refresh every existing snapshot

Refresh a snapshot only after checking that the new output is right: the diff of
tests/golden/ in git shows exactly what changed (`git diff tests/golden`).
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from mevzuat_parser import parse_document          # noqa: E402
from mevzuat_parser.checks import snapshot          # noqa: E402

GOLDEN_DIR = ROOT / "tests" / "golden"


def write(doc_id):
    path = GOLDEN_DIR / f"{doc_id}.json"
    path.write_text(json.dumps(snapshot(parse_document(doc_id)), ensure_ascii=False, indent=1) + "\n")
    print("wrote", path.relative_to(ROOT))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("ids", nargs="*")
    p.add_argument("--all", action="store_true")
    a = p.parse_args()
    ids = a.ids or (sorted(f.stem for f in GOLDEN_DIR.glob("*.json")) if a.all else [])
    if not ids:
        p.error("give document ids or --all")
    for doc_id in ids:
        write(doc_id)
