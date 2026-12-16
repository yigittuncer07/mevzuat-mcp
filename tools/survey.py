#!/usr/bin/env python3
"""Count how often block patterns occur across the corpus.

    python tools/survey.py 'REGEX' [--types 1,8] [--show 5] [--field kind]

Prints how many documents / blocks match, and a few examples. Used to decide
whether a rule is general or belongs in a patch.
"""
import argparse
import collections
import re
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mevzuat_parser import corpus
from mevzuat_parser.extract import extract_blocks


def scan(args):
    doc_id, pattern, group = args
    regex = re.compile(pattern)
    hits = []
    for block in extract_blocks(corpus.source_path(doc_id).read_bytes()):
        m = regex.search(block.text)
        if m:
            key = m.group(group) if group is not None else None
            hits.append((key, block.kind, block.text[:160]))
    return doc_id, hits


def main():
    p = argparse.ArgumentParser()
    p.add_argument("pattern")
    p.add_argument("--types", default=",".join(map(str, corpus.PRIORITY_TYPES)))
    p.add_argument("--show", type=int, default=8)
    p.add_argument("--group", type=int, help="count distinct values of this regex group")
    a = p.parse_args()
    ids = corpus.list_documents([int(t) for t in a.types.split(",")])
    with Pool() as pool:
        results = pool.map(scan, [(i, a.pattern, a.group) for i in ids], chunksize=20)
    docs = [(i, h) for i, h in results if h]
    print(f"{len(docs)} of {len(ids)} documents, {sum(len(h) for _, h in docs)} blocks match")
    if a.group is not None:
        counter = collections.Counter(k for _, h in docs for k, _, _ in h)
        for k, n in counter.most_common(40):
            print(f"{n:7d}  {k!r}")
    for doc_id, hits in (docs[:: max(1, len(docs) // a.show)][: a.show] if a.show else []):
        print(f"--- {doc_id}")
        for _, kind, text in hits[:3]:
            print(f"    [{kind}] {text}")


if __name__ == "__main__":
    main()
