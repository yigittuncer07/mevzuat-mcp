# mevzuat-mcp

Turns the documents downloaded from mevzuat.gov.tr (`mevzuat_data/`, produced by
`pull.py`) into clean, article-level chunks for Elasticsearch and an MCP server.

**Current focus: the parser.** This file is both the plan and the working log;
keep it up to date.

## Goal

A lossless parser: every visible piece of text in a source document ends up in
exactly one chunk. The base chunk is one article (madde), with its context
(document title/type/number/dates, heading path, article title, footnotes).
Chunks are read by an LLM or a human, so clean text with the right context
matters more than fine-grained tagging.

Priority types (everything else comes later):

| code | type | docs |
|---|---|---|
| 1.5.2709 | Anayasa (filed under Kanun) | 1 |
| 1 | Kanun | 909 |
| 19 | Cumhurbaşkanlığı Kararnamesi | 33 |
| 4 | Kanun Hükmünde Kararname | 63 |
| 21 | Cumhurbaşkanlığı Yönetmeliği | 180 |
| 3 | Bakanlar Kurulu Yönetmeliği | 148 |
| 7 | Kurum ve Kuruluş Yönetmeliği | 3662 |
| 8 | Üniversite Yönetmeliği | 5037 |

## Principles

- Readable code over clever code; fewer rules over more features.
- One shared pipeline; per-type differences live in small profiles.
- One-off broken documents get a per-file patch, never a change to a shared rule.
- Every change is checked against the whole corpus, not a handful of files.

## Architecture (planned)

```
src/mevzuat_parser/
  extract.py     Word HTML -> list of clean blocks (paragraph / table / footnote)
  structure.py   blocks -> document tree (header, headings, articles, annexes)
  profiles.py    per-type rule differences
  patches.py     per-document fixes, keyed by document id
  chunk.py       tree -> chunk records with context
  checks.py      invariants run on every parsed document
tools/           dev scripts (corpus runner, show, find, diff vs baseline)
tests/           golden documents with hand-checked expected output
```

Three stages:

1. **Extract**: fix encoding, rejoin Word's soft line wraps, normalise whitespace,
   pull out footnotes and tables. Knows nothing about law structure.
2. **Structure**: shared rules recognise the header block, headings
   (KISIM / BÖLÜM / ...), article starts (`MADDE 1 –`, `Madde 1-`, `Geçici Madde`,
   `Ek Madde`), article titles, footnotes, annexes.
3. **Chunk**: one record per article, plus records for preamble, header, annexes.
   Footnotes are attached to the chunk that references them. Amendment notes
   (`(Değişik: ...)`) stay inline as written.

Output: one JSONL file per document under `out/` (git-ignored).

## Development environment (planned)

- Corpus runner: parses every priority document in parallel, writes outputs,
  prints stats and every invariant violation.
- Baseline diff: fingerprints each document's output; after a change, lists which
  documents changed and shows sample diffs.
- Invariants: no lost text, no empty articles, article numbers in order (gaps
  explained), no unsplit article start inside an article body, footnote refs
  resolved, no swallowed headings.
- Golden tests: a set of representative documents with hand-checked output.

## Decisions

- Dependencies: `lxml`, `pytest`.
- Only the current consolidated text; no reconstruction of historical versions.
- Repealed (mülga) articles are kept as their own small chunks.
- Tables become pipe-separated text inside their chunk.
- The 42 `iframe-short` documents contain no text (only a "click here" link);
  they are a crawler gap, reported but not parsed.

## Progress log

- 2026-12-16: surveyed the data, wrote this plan.
