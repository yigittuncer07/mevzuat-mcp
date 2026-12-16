#!/usr/bin/env python3
"""Parse every source document, check the output, and report.

    python tools/check.py                    # all priority types
    python tools/check.py --types 1,19       # some types
    python tools/check.py --ids 1.5.2709     # some documents
    python tools/check.py --issues missed_start --show 20

Writes parsed/<type>/<id>.json for every document, and:
    parsed/_report.json    every issue of every document
    parsed/_changes.txt    which documents' output changed since the last run, and how

Exit code 1 if any document crashed or failed the lossless check.
"""

import argparse
import collections
import difflib
import json
import sys
import time
import traceback
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from mevzuat_parser import corpus, parse_html
from mevzuat_parser.checks import lossless, structure_issues

OUT = ROOT / "parsed"


def process(doc_id):
    """Parse one document; returns a small summary (the record itself is written to disk)."""
    out_path = OUT / str(corpus.doc_type(doc_id)) / f"{doc_id}.json"
    try:
        raw = corpus.source_path(doc_id).read_bytes()
        record = parse_html(doc_id, raw)
        lost = lossless(record, raw)
        issues = structure_issues(record)
    except Exception:
        return {"id": doc_id, "crash": traceback.format_exc(limit=4)}

    new_text = json.dumps(record, ensure_ascii=False, indent=1)
    old_text = out_path.read_text(encoding="utf-8") if out_path.exists() else None
    change = None
    if old_text != new_text:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(new_text, encoding="utf-8")
        change = describe_change(old_text, record)
    kinds = collections.Counter(c["kind"] for c in record["chunks"])
    article_kinds = collections.Counter(c["article_kind"] for c in record["chunks"] if c["kind"] == "article")
    return {"id": doc_id, "lossless": lost, "issues": issues, "change": change,
            "chunks": dict(kinds), "article_kinds": dict(article_kinds), "headings": len(record["headings"])}


def outline(record):
    """One line per heading/chunk: what changes when the structure changes."""
    lines, headings = [], record["headings"]
    for i, chunk in enumerate(record["chunks"]):
        lines += [f"  # {h['text'][:90]}" for h in headings if h["before_chunk"] == i]
        first = chunk["text"].split("\n")[0][:70]
        lines.append(f"  {chunk['id'].split('/')[-1]:22} {chunk['title'][:40]!r:44} {len(chunk['text']):6}  {first}")
    return lines


def describe_change(old_text, record):
    if old_text is None:
        return "new"
    try:
        old = json.loads(old_text)
    except json.JSONDecodeError:
        return "old output unreadable"
    diff = list(difflib.unified_diff(outline(old), outline(record), lineterm="", n=1))[2:]
    if not diff:
        return "text or metadata changed (same outline)"
    return "\n".join(diff[:40]) + ("\n  ..." if len(diff) > 40 else "")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--types", help="comma-separated type codes (default: priority types)")
    p.add_argument("--ids", help="comma-separated document ids")
    p.add_argument("--issues", help="print the documents with these issue codes (comma-separated, or 'all')")
    p.add_argument("--show", type=int, default=10, help="how many examples to print per issue code")
    a = p.parse_args()

    types = [int(t) for t in a.types.split(",")] if a.types else corpus.PRIORITY_TYPES
    ids = a.ids.split(",") if a.ids else corpus.list_documents(types)
    started = time.time()
    with Pool() as pool:
        results = pool.map(process, ids, chunksize=8)
    elapsed = time.time() - started

    print_table(ids, results, types if not a.ids else sorted({corpus.doc_type(i) for i in ids}))
    print_issue_counts(results)
    if a.issues:
        print_issue_examples(results, a.issues, a.show)
    print_failures(results)
    report_changes(results, full_run=not a.ids)
    print(f"\n{len(ids)} documents in {elapsed:.1f}s")

    if not a.ids and not a.types:
        report = {r["id"]: {k: r.get(k) for k in ("crash", "lossless", "issues")} for r in results}
        (OUT / "_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if any(r.get("crash") or r.get("lossless") for r in results) else 0


def print_table(ids, results, types):
    """Per type: files found vs parsed, the checks, and chunk counts. The
    Constitution (filed under Kanun) also gets a row of its own."""
    def add(row, r):
        if r.get("crash"):
            row["crashed"] += 1
            return
        row["parsed"] += 1
        row["lossless ok"] += not r["lossless"]
        row["with issues"] += bool(r["issues"])
        row["articles"] += r["chunks"].get("article", 0)
        row["other chunks"] += sum(v for k, v in r["chunks"].items() if k != "article")
        for kind, n in r["article_kinds"].items():
            row[kind] += n

    found = collections.Counter(corpus.doc_type(i) for i in ids)
    rows = collections.defaultdict(collections.Counter)
    for r in results:
        add(rows[corpus.doc_type(r["id"])], r)
        if r["id"] == corpus.CONSTITUTION_ID:
            add(rows["anayasa"], r)
    found["anayasa"] = int(corpus.CONSTITUTION_ID in ids)

    cols = ["found", "parsed", "crashed", "lossless ok", "with issues", "articles", "other chunks"]
    kinds = ["Madde", "Geçici Madde", "Ek Madde", "Ek Geçici Madde", "Mükerrer Madde", "Muvakkat Madde"]
    names = {t: f"{t} {corpus.TYPE_NAMES.get(t, '')}" for t in types}
    names["anayasa"] = f"  incl. {corpus.CONSTITUTION_ID} Anayasa"
    order = [t for t in types for t in ([t, "anayasa"] if t == 1 and found["anayasa"] else [t])]
    total = collections.Counter()
    for columns, w in ((cols, 13), (kinds, 17)):
        print(f"{'type' if columns is cols else 'articles by kind':34}" + "".join(f"{c:>{w}}" for c in columns))
        for t in order:
            values = {"found": found[t], **rows[t]}
            if columns is cols and t != "anayasa":
                total.update(values)
            print(f"{names[t][:34]:34}" + "".join(f"{values.get(c, 0):>{w}}" for c in columns))
        print(f"{'TOTAL':34}" + "".join(f"{total.get(c, 0):>{w}}" for c in columns) + "\n")


def print_issue_counts(results):
    docs, hits = collections.Counter(), collections.Counter()
    for r in results:
        codes = [code for code, _, _ in r.get("issues", [])]
        hits.update(codes)
        docs.update(set(codes))
    if hits:
        print("\nissue                 documents      hits")
        for code, n in hits.most_common():
            print(f"{code:20} {docs[code]:10} {n:9}")


def print_issue_examples(results, codes, show):
    wanted = None if codes == "all" else set(codes.split(","))
    by_code = collections.defaultdict(list)
    for r in results:
        for code, chunk, detail in r.get("issues", []):
            if wanted is None or code in wanted:
                by_code[code].append((r["id"], chunk, detail))
    for code, items in by_code.items():
        step = max(1, len(items) // show)
        print(f"\n== {code} ({len(items)})")
        for doc_id, chunk, detail in items[::step][:show]:
            print(f"  {chunk or doc_id}: {detail}")


def print_failures(results):
    crashes = [r for r in results if r.get("crash")]
    lost = [r for r in results if r.get("lossless")]
    for r in crashes[:5]:
        print(f"\nCRASH {r['id']}\n{r['crash']}")
    for r in lost[:10]:
        print(f"\nLOSSLESS FAIL {r['id']}: {r['lossless']}")
    if len(lost) > 10:
        print(f"... and {len(lost) - 10} more lossless failures: {' '.join(r['id'] for r in lost[10:60])}")


def report_changes(results, full_run):
    changed = [r for r in results if r.get("change")]
    if not changed:
        print("\nno output changed since the last run")
        return
    lines = [f"{r['id']}: {r['change'] if r['change'] in ('new',) else ''}\n{r['change'] if r['change'] != 'new' else ''}"
             for r in changed]
    (OUT / "_changes.txt").write_text("\n".join(lines), encoding="utf-8")
    new = sum(r["change"] == "new" for r in changed)
    print(f"\n{len(changed)} documents changed since the last run ({new} new); details in parsed/_changes.txt")
    for r in [r for r in changed if r["change"] != "new"][:3]:
        print(f"--- {r['id']}\n{r['change'][:1500]}")


if __name__ == "__main__":
    sys.exit(main())
