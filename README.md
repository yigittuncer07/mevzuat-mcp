# mevzuat-mcp

Turns the mevzuat.gov.tr crawl (`mevzuat_data/`, made by `pull.py`) into
article-level chunks for Elasticsearch, to be served later through an MCP server.

This README is also the working plan. It is updated as the work goes on.

## Goal

A **lossless** parser: every visible piece of text in a source document ends
up in exactly one chunk. The base chunk is one **article** (madde), carrying
enough context to be read on its own: document title, type, number, dates,
heading path (KISIM / BÖLÜM / ...), article title and the footnotes it cites.

Readers are LLMs and people, so clean text with context matters more than
fine-grained tagging. Fewer rules beat more features.

### Scope, in priority order

| Code | Type | Docs |
|---|---|---|
| 1.5.2709 | Anayasa (Constitution, filed under Kanun) | 1 |
| 1 | Kanun | 909 |
| 19 | Cumhurbaşkanlığı Kararnamesi (CBK) | 33 |
| 4 | Kanun Hükmünde Kararname (KHK) | 63 |
| 21 | Cumhurbaşkanlığı Yönetmeliği | 180 |
| 3 | Bakanlar Kurulu Yönetmeliği | 148 |
| 7 | Kurum ve Kuruluş Yönetmeliği | 3662 |
| 8 | Üniversite Yönetmeliği | 5037 |

The other types (Tüzük, Tebliğ, PDFs of types 20/22, ...) come only after these.

### Rules for this work

- Data comes only from `mevzuat_data/`. No internet.
- Readable code over clever code; the owner will maintain it.
- One odd document gets a **patch** of its own, never a change to a shared rule.
- Standard library plus `pytest` only (lxml isn't available offline; `html.parser` is enough).

## Source data facts

- All in-scope documents are Word "filtered" HTML (`docs/<type>/<id>.html`, UTF-8)
  with a `<id>.meta.json` beside them. `inventory/<type>.jsonl` has the listing
  metadata (title, Resmî Gazete date and number, acceptance date).
- Word wraps lines inside paragraphs, sometimes mid-construct
  (`Madde` / `21 – ...`). Paragraphs must be rejoined before anything else.
- Footnotes are Word footnotes: `[n]` linked to `#_ftnN`, notes at the end.
- 42 documents have variant `iframe-short`: a "click to see the text"
  placeholder with no content. The parser marks them; the crawler must fetch them.

## Architecture

```
src/mevzuat_parser/
  extract.py    HTML -> list of Block (paragraph / table / footnote); text cleanup only
  structure.py  Blocks -> document tree using shared rules (header, headings, articles, annexes)
  profiles.py   small per-type differences (Constitution, old laws, regulations, ...)
  chunk.py      tree -> chunk records with context
  patches.py    per-document fixes keyed by document id
  model.py      dataclasses shared by the stages
tools/          development commands (corpus run, diff, show, find)
tests/          pytest: hand-checked golden documents + unit tests
parsed/         output, one JSONL per document (gitignored)
```

Pipeline: `extract -> patches -> structure (+ profile) -> chunk`.

## Development environment

- `tools/run_corpus.py`: parse every in-scope document in parallel, run the checks,
  write output and a per-document fingerprint, print statistics.
- `tools/diff_runs.py`: compare two runs; list the documents whose output changed,
  with sample diffs. This is the regression net over the whole corpus.
- `tools/show.py <id>`: print one document's chunks readably.
- `tools/find.py <regex>`: find documents whose text matches.
- Checks on every document:
  - no text lost (source text == joined chunk texts, after normalization)
  - no empty articles
  - article numbers increase; gaps must be explained
  - no article start buried inside another article
  - every footnote reference resolves
  - no heading swallowed into article text
- `tests/golden/`: 40-60 representative documents with hand-checked expected output.

## Plan / status

- [ ] 0. Setup: package skeleton, survey script counting format features across the corpus
- [ ] 1. Extraction + checks + corpus tools
- [ ] 2. Constitution and Kanun
- [ ] 3. CBK and KHK
- [ ] 4. Regulations: 21, 3, 7, 8
- [ ] 5. Hardening: patches, golden set, docs on how to fix a broken document

## Decisions

- Current consolidated text only; past versions are not rebuilt from amendment notes.
- Amendment notes like `(Değişik: 3/10/2001-4709/6 md.)` stay in the text verbatim.
- Repealed (mülga) articles stay as their own small chunks.
- Tables are rendered as pipe-separated text inside their chunk.
- Footnotes are attached to the chunk that cites them.
