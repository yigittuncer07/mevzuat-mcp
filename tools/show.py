#!/usr/bin/env python3
"""Print a parsed document in readable form (parses it fresh, does not read parsed/).

    python tools/show.py ID                  # outline: headings and chunks, first line of each
    python tools/show.py ID --full           # every chunk in full
    python tools/show.py ID --chunk madde-12 # one chunk in full, with its context fields
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mevzuat_parser import parse_document
from mevzuat_parser.checks import structure_issues

p = argparse.ArgumentParser()
p.add_argument("doc_id")
p.add_argument("--full", action="store_true")
p.add_argument("--brief", action="store_true", help="one line per chunk")
p.add_argument("--chunk")
p.add_argument("--around", help="chunk name: print it with its neighbours")
p.add_argument("--width", type=int, default=110)
a = p.parse_args()

if "/" in a.doc_id:                      # accept "ID/chunk-name" as printed by check.py
    a.doc_id, a.around = a.doc_id.split("/", 1)
record = parse_document(a.doc_id)
if a.around:
    names = [c["id"].split("/")[-1] for c in record["chunks"]]
    at = names.index(a.around)
    for chunk in record["chunks"][max(0, at - 2):at + 2]:
        heads = [h["text"][:80] for h in record["headings"] if h["before_chunk"] == record["chunks"].index(chunk)]
        for h in heads:
            print(f"  # {h}")
        print(f"{'>>' if chunk['id'].endswith('/' + a.around) else '  '} {chunk['id']}  title={chunk['title'][:60]!r}")
        lines = chunk["text"].split("\n")
        for line in lines[:4] + (["..."] + lines[-2:] if len(lines) > 6 else lines[4:]):
            print(f"      | {line[:a.width]}")
    sys.exit()
if a.chunk:
    for chunk in record["chunks"]:
        if chunk["id"].endswith("/" + a.chunk):
            print(json.dumps(chunk, ensure_ascii=False, indent=1))
    sys.exit()

print(f"{record['id']}  {record['type_name']}  no {record['number']}  {record['dates']}")
print(f"title:  {record['title']}")
print("header: " + record["header"].replace("\n", "\n        "))
headings = record["headings"]
for i, chunk in enumerate(record["chunks"] + [None]):
    for h in headings:
        if h["before_chunk"] == i:
            print(f"\n{'  ' * min(h['level'], 8)}# [{h['level']}] {h['text'][:a.width]}")
    if chunk is None:
        break
    name = chunk["id"].split("/")[-1]
    if a.brief:
        first = chunk["text"].split("\n")[0] if not chunk["title"] else chunk["text"].split("\n")[1:2] or [""]
        first = first if isinstance(first, str) else first[0]
        print(f"  {name:20} {chunk['title'][:45]!r:48} {len(chunk['text']):6}  {first[:a.width - 80]}")
        continue
    print(f"  {name:20} {chunk['title'][:50]!r}")
    lines = chunk["text"].split("\n")
    for line in lines if a.full else lines[:3]:
        print(f"      | {line[:a.width]}")
    if not a.full and len(lines) > 3:
        print(f"      | ... ({len(lines)} lines)")
print(f"\nfootnotes: {len(record['footnotes'])}")
for issue in structure_issues(record):
    print("ISSUE", issue)
