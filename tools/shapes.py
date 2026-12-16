#!/usr/bin/env python3
"""Show the distinct "shapes" of blocks matching a regex (digits -> N, letters kept).

    python tools/shapes.py 'REGEX' [--types 1,8] [--top 60]

The match itself is shape-normalised and counted, with one example document each.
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

PATTERN = None


def scan(args):
    doc_id, pattern = args
    regex = re.compile(pattern)
    out = []
    for block in extract_blocks(corpus.source_path(doc_id).read_bytes()):
        m = regex.search(block.text)
        if m:
            out.append((re.sub(r"\d+", "N", m.group(0)), doc_id, block.text[:120]))
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("pattern")
    p.add_argument("--types", default=",".join(map(str, corpus.PRIORITY_TYPES)))
    p.add_argument("--top", type=int, default=60)
    a = p.parse_args()
    ids = corpus.list_documents([int(t) for t in a.types.split(",")])
    counts, docs, example = collections.Counter(), collections.defaultdict(set), {}
    with Pool() as pool:
        for hits in pool.imap_unordered(scan, [(i, a.pattern) for i in ids], chunksize=20):
            for shape, doc_id, text in hits:
                counts[shape] += 1
                docs[shape].add(doc_id)
                example.setdefault(shape, (doc_id, text))
    for shape, n in counts.most_common(a.top):
        print(f"{n:7d} {len(docs[shape]):5d}d  {shape!r:40}  {example[shape][0]}: {example[shape][1][:70]!r}")
    print(f"{len(counts)} shapes")


if __name__ == "__main__":
    main()
