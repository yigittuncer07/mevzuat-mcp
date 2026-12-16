#!/usr/bin/env python3
"""Print the extracted blocks of a document.

    python tools/blocks.py ID [START [END]] [--grep REGEX]
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mevzuat_parser import corpus
from mevzuat_parser.extract import extract_blocks

p = argparse.ArgumentParser()
p.add_argument("doc_id")
p.add_argument("start", nargs="?", type=int, default=0)
p.add_argument("end", nargs="?", type=int, default=None)
p.add_argument("--grep")
p.add_argument("--width", type=int, default=150)
a = p.parse_args()
blocks = extract_blocks(corpus.source_path(a.doc_id).read_bytes())
for i, b in enumerate(blocks[a.start:a.end], a.start):
    if a.grep and not re.search(a.grep, b.text):
        continue
    flags = ("B" if b.bold else "-") + ("C" if b.center else "-")
    kind = {"p": " ", "row": f"T{b.table}", "footnote": "F"}[b.kind]
    print(f"{i:5d} {kind:3} {flags} {b.text[:a.width]}")
print(f"({len(blocks)} blocks)", file=sys.stderr)
