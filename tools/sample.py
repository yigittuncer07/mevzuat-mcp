#!/usr/bin/env python3
"""Print random chunks from parsed/ output, filtered by kind / type / text.

    python tools/sample.py --kind annex --n 5
    python tools/sample.py --types 1 --kind article --grep 'Mülga' --n 3
"""
import argparse
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser()
p.add_argument("--kind")
p.add_argument("--types")
p.add_argument("--grep")
p.add_argument("--n", type=int, default=5)
p.add_argument("--seed", type=int, default=0)
p.add_argument("--lines", type=int, default=6)
p.add_argument("--json", action="store_true", help="print whole chunk records")
a = p.parse_args()

files = sorted((ROOT / "parsed").glob("*/*.json"))
if a.types:
    files = [f for f in files if f.parent.name in a.types.split(",")]
random.seed(a.seed)
random.shuffle(files)
shown = 0
for f in files:
    record = json.loads(f.read_text(encoding="utf-8"))
    chunks = [c for c in record["chunks"] if (not a.kind or c["kind"] == a.kind)
              and (not a.grep or re.search(a.grep, c["text"]))]
    if not chunks:
        continue
    c = random.choice(chunks)
    if a.json:
        print(json.dumps(c, ensure_ascii=False, indent=1))
    else:
        print(f"=== {c['id']}  [{c['kind']}] {c['article_kind']} {c['number']} title={c['title'][:60]!r}")
        print(f"    path={c['path']}")
        lines = c["text"].split("\n")
        for line in lines[:a.lines]:
            print(f"    | {line[:140]}")
        if len(lines) > a.lines:
            print(f"    | ... {len(lines)} lines")
    shown += 1
    if shown >= a.n:
        break
