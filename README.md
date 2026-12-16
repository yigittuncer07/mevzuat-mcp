# mevzuat-mcp

Turns the documents downloaded from mevzuat.gov.tr (`mevzuat_data/`, produced by
`pull.py`) into clean, article-level chunks for Elasticsearch and, later, an MCP
server.

**Current focus: the parser.** This file is both the documentation and the
working log; keep it up to date.

## Goal

A lossless parser. Every visible piece of text in a source document ends up in
the output exactly once and in order. The base chunk is one article (madde),
carrying its context: the document's type, number, title and dates, the heading
path (KISIM / BÖLÜM / ...), the article title and its footnotes.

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
- One shared pipeline for all types.
- A single broken document gets a patch (`patches.py`), never a change to a shared rule.
- Every change is checked against the whole corpus, not a handful of files.
- The source data is never modified.

## Quick start

```
python -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/python tools/check.py          # parse + check every priority document (~1 min)
.venv/bin/python -m pytest               # unit tests + golden snapshots
```

## Architecture

```
src/mevzuat_parser/
  __init__.py    parse_document(id): the whole pipeline for one document
  corpus.py      where the source files and the listing metadata are
  extract.py     stage 1: Word HTML -> list of Blocks
  structure.py   stage 2: Blocks -> header, Headings, Segments
  chunk.py       stage 3: Segments -> one JSON record per document
  patches.py     per-document fixes, keyed by document id
  checks.py      the lossless check, structure heuristics, golden snapshots
  text.py        Turkish case folding and other small text helpers
tools/           dev scripts (see below)
tests/           unit tests and golden snapshots
```

### Stage 1: extract (`extract.py`)

The sources are Microsoft Word "filtered HTML" inside the site's page frame.
`extract_blocks` walks the HTML and returns a flat list of `Block`s. Each block
is one paragraph of clean text with a few facts about it: whether it is bold
or centred, whether it is a footnote (Word's `<div id=ftnN>`), or whether it is a
table row (cells joined with ` | `). Layout tables are common (some pages wrap
the whole text in one). A row with at most one non-empty cell is therefore read
as ordinary paragraphs. Stage 1 knows nothing about law structure.

Some pages had their markup converted to Turkish case (`<DIV>` became `<dıv>`).
libxml2 drops everything after such a tag, so tag names are written in ASCII
before parsing.

### Stage 2: structure (`structure.py`)

Every block gets one role. The rules are tried in this order:

1. **Article starts** (`ARTICLE_START`): `MADDE 1 –`, `Madde 5-`, `Geçici Madde 3 –`,
   `EK MADDE 2-`, `MADDE 35/A-`, `Madde 56-62 – (Mülga)`, typos such as `MADE 36`.
   `article_start()` also rejects references ("Madde 13'de ...", "Madde 21-b ila ...").
2. **Heading labels** (`heading_label`): KİTAP, KISIM, BAP, BÖLÜM, FASIL, AYIRIM, KESİM
   with an ordinal ("İKİNCİ BÖLÜM", "I. BÖLÜM", "BÖLÜM - 1"). Each label word has a level.
3. **Header** (`_header_end`): the title lines at the top (matched loosely
   against the listing title) and the number/date fields under them.
4. **End matter** (`_mark_end_matter`, only after the first article):
   - annexes (`ANNEX_START`: "EK-1", "(I) SAYILI CETVEL", ...);
   - editorial notes (a `_____` line, or the list of amending acts);
   - "... İŞLENEMEYEN HÜKÜMLER" sections (provisions of amending acts that were
     not merged into the text), together with their source-law lines.
5. **Quoted articles** (`_unmark_quoted_articles`): an amending text quotes
   articles of another law ("... aşağıdaki şekilde değiştirilmiştir: MADDE 12 –").
   A start whose number does not fit the running numbering, after such a cue,
   is body text.
6. **Heading names**: the short lines after a label ("BİRİNCİ BÖLÜM" / "Genel Hükümler").
7. **Article titles and sub-headings**: the short line right before an article start
   is its title. Strong (bold/centred/outlined) lines before that are unlabelled
   sub-headings, ranked below the labelled headings ("I.", "A.", "1." outline
   markers rank among themselves).

`_build_parts` then walks the roles. It keeps the path of open headings (a new
heading closes the open ones at its level or below) and cuts the text into
`Segment`s:
- `article`: an article, with its title lines;
- `preamble`: text before the first article;
- `text`: text after a heading but outside any article;
- `annex`: the body of an annex;
- `note`: an editorial note.

A `GEÇİCİ MADDELER` sub-heading turns the plain `MADDE n` articles under it into
`Geçici Madde`.

### Stage 3: chunk (`chunk.py`)

Output: one JSON file per document, `parsed/<type>/<id>.json` (git-ignored):

```
{ "id", "type", "type_name", "number", "title", "url", "dates": {resmi_gazete, resmi_gazete_sayi, kabul},
  "header":    the title and number/date lines, as written,
  "headings":  [{text, kind, label, name, level, before_chunk}],   // every heading, in order
  "footnotes": [{id, text}],
  "chunks":    [chunk, ...] }
```

A chunk (`tools/sample.py` shows random ones):

```json
{
 "id": "1.5.5235/madde-5",
 "kind": "article",                  // article | preamble | text | annex | note
 "article_kind": "Madde",            // Madde | Geçici Madde | Ek Madde | Ek Geçici Madde | Mükerrer Madde | Muvakkat Madde
 "number": "5",                      // "5", "35/A", "56-62", "" (unnumbered "Geçici Madde –")
 "title": "Hukuk mahkemelerinin kuruluşu",
 "status": null,                     // null | "repealed" | "annulled" | "merged" (see below)
 "path": ["İKİNCİ KISIM: Adlî Yargı İlk Derece Mahkemeleri", "BİRİNCİ BÖLÜM: Hukuk Mahkemeleri"],
 "text": "Hukuk mahkemelerinin kuruluşu\nMadde 5- Hukuk mahkemeleri, ...",
 "footnotes": [{"id": "1", "text": "[1] 22/7/2020 tarihli ve 7251 sayılı Kanunun ..."}],
 "document": {"id": "1.5.5235", "type": 1, "type_name": "Kanun", "number": "5235",
              "title": "ADLÎ YARGI İLK DERECE ...", "dates": {...}}
}
```

`status` says what the text records about an article whose text is gone. It is
set only when the article's whole body after its label is one parenthesised note.
The last action in the note counts:
- `repealed`: `(Mülga: ...)`, `yürürlükten kaldırılmıştır`;
- `annulled`: `(İptal: Anayasa Mahkemesinin ...)`;
- `merged`: an article of an amending act, written into the law it amended
  (`(... ile ilgili olup yerine işlenmiştir.)`).

`null` means the article's text is present. That is not a claim that the article
is in force: the parser cannot know whether a temporary article has expired or a
provision has yet to take effect, so it does not guess.

Chunk text is the source text as written (one line per paragraph), including
amendment marks such as `(Değişik: 18/6/2014–6545/48 md.)` and footnote marks
`[5]`. The footnotes a chunk refers to are copied into it. Chunk ids are unique
within a document: a repeated number (e.g. "Geçici Madde 1" of several amending
acts in an İŞLENEMEYEN section) gets `~2`, `~3`.

## Checks

`tools/check.py` parses every priority document in parallel and prints:
- per type: files found, parsed, crashed, passing the lossless check, documents
  with issues, articles and other chunks;
- issue counts.

It writes `parsed/_report.json` with every issue, and `parsed/_changes.txt` with
the outline diff of every document whose output changed since the last run.
Read that diff after each rule change. It exits with 1 on any crash or lossless
failure.

```
python tools/check.py                         # all priority types
python tools/check.py --types 7,8             # some types
python tools/check.py --ids 1.5.2709          # some documents
python tools/check.py --issues odd_title --show 30
```

**Lossless** (`checks.lossless`) is the hard guarantee. It reconstructs the text
from the record in reading order (header, then headings and chunks interleaved,
then footnotes) and compares it with the source text. Both are normalised: NFC,
no whitespace, no invisible or control characters, no ` | `. The source text is
made by plain tag stripping, deliberately without lxml, so text the HTML parser
loses shows up as a failure instead of hiding. Any dropped, duplicated or
reordered text fails; `tests/test_lossless.py` proves it.

The **structure issues** are heuristics: a hit is something to look at, not
always a bug.

| issue | meaning |
|---|---|
| `no_articles` | no article found (see exceptions below) |
| `no_header` | no title found at the top |
| `missing_context` | a chunk without the document's id, type, number, title, Resmî Gazete date, or an article without its kind |
| `number_order` | an article number not after the previous one of its kind (many are numbering errors in the source) |
| `missed_start` | a line inside an article looks like an article start (often a quotation) |
| `empty_article` | an article with only its label |
| `odd_title` | an article title over 150 characters or ending in "." |
| `long_heading` | a heading name over 200 characters |
| `large_preamble` / `large_text` | over 3000 characters outside any article |

## Dev tools

| tool | use |
|---|---|
| `tools/check.py` | the corpus runner above |
| `tools/show.py ID` | outline of a parsed document; `--brief` one line per chunk; `--full`; `ID/madde-5` one chunk with its neighbours |
| `tools/blocks.py ID [start end] [--grep RE]` | the extracted blocks with their flags (B bold, C centred, T table) |
| `tools/sample.py` | random chunks: `--types 7 --kind article --n 2 --json` |
| `tools/survey.py`, `tools/shapes.py` | count line shapes across the corpus, to design or test a rule |
| `tools/golden.py` | write golden snapshots |

## Tests

```
.venv/bin/python -m pytest
```

- `tests/test_rules.py`: the shared rules on real lines, the tricky ones included.
- `tests/test_lossless.py`: the lossless check catches dropped, duplicated and
  reordered text, and text the HTML parser loses.
- `tests/test_golden.py`: golden snapshots of at least 5 documents per priority
  type, including the hardest formats. These include the Constitution; laws
  with KİTAP/KISIM/BÖLÜM, annexes, İŞLENEMEYEN sections and quoted articles;
  old regulations without "Madde"; pages with Turkish-case tags or stray
  footnotes; and the patched document. Each snapshot (`checks.snapshot`) is
  the outline of one document: headings, then each chunk's id, kind, number,
  title, path and footnotes, plus the length, hash and start of its text. Any
  change in how the text is cut fails the test.

When a rule change is meant to change a snapshot, check the new output, then
refresh it and review the diff:

```
.venv/bin/python tools/golden.py 1.5.2709     # one document (also adds a new one)
.venv/bin/python tools/golden.py --all        # every snapshot
git diff tests/golden
```

The tests read `mevzuat_data/`, so they need the downloaded data.

## Adding a file-specific patch

Use a patch when one document breaks a rule that is right for the rest of the
corpus. Do not use one for a pattern seen in several documents: that needs a
shared rule.

1. Find the blocks: `python tools/blocks.py 7.5.5489 --grep "Madde -56"`.
2. In `src/mevzuat_parser/patches.py`, write a function that takes and returns
   the block list. Register it with `@patch("<document id>")`, with a comment
   saying what is wrong with the source. A patch never changes text (the
   lossless check would fail). It only changes how blocks are cut or read. The
   helpers:
   - `find(blocks, starts_with)`: the index of the only block starting with
     that text (it fails loudly if the source changes);
   - `split_block(blocks, index, before)`: splits one block in two;
   - `mark_article(blocks, starts_with, kind, number)`: forces an article start
     the rules missed.

   ```python
   @patch("7.5.5489")
   def dash_before_number(blocks):
       # "Madde -56 a) Müfettişler ...": the dash is typed before the number.
       return mark_article(blocks, "Madde -56 a)", "Madde", "56")
   ```
3. Run `python tools/check.py --ids <id>` and `python tools/show.py <id>`, and add
   the document to the golden snapshots with `python tools/golden.py <id>`.

Current patches: 7.5.5489 (an article start written `Madde -56`), 1.5.6322 (a range
written `MADDE 4 – ilâ 13 –`).

## Known exceptions

Every priority document is parsed and passes the lossless check. These
documents have no articles: their text is a single `preamble` chunk, a few
chunks split at headings, or only the header. This is correct, since the source has no "Madde":

- 3.3.3020, 3.3.38711, 3.3.47020, 3.3.213013, 3.3.311208, 7.5.4168, 7.5.4640,
  7.5.5573, 7.5.5864, 7.5.6798, 7.5.13933, 21.3.46142: old regulations written
  as numbered paragraphs (`1 –`, `01.`, `1.1.`) instead of articles.
- 3.3.45733: articles numbered `Madde: I`, `Madde: II` (Roman, after a colon).
- 7.5.4754: a scanned page (53 images): its only text is the title.
- 7.5.11300: only a note that the regulation was annulled by the Danıştay.
- 7.5.10391: an `iframe-short` page that has only a "click here" link and no text
  (a crawler gap).

The remaining structure issues (about 2% of documents, see `parsed/_report.json`)
are mostly faithful to the source:
- numbering errors in the source (duplicate numbers, 11/A before 11);
- genuine long titles and headings;
- quotations of other laws' articles.

## Decisions

- Dependencies: `lxml`, `pytest`.
- Only the current consolidated text; no reconstruction of historical versions.
- Repealed (mülga) articles are kept as their own small chunks, with a `status`
  (no "in force" value: the text cannot tell us that).
- Tables become ` | `-separated rows inside their chunk.
- Editorial notes (the list of amending acts at the end) are `note` chunks with
  an empty path. One list is one note.
- Annexes are top-level headings; their text is an `annex` chunk, and an annex
  written as articles keeps its articles (with the annex in their path).

## Progress log

- 2026-12-16: surveyed the data and wrote the plan. Built the pipeline (extract /
  structure / chunk), the corpus runner and the dev tools. Rules for headings,
  annexes, İŞLENEMEYEN sections and quoted articles. The lossless check now runs
  against an lxml-independent reference, which found pages with `<dıv>` tags.
  Added tests, golden snapshots and the patch mechanism. Tightened the
  note and annex rules, and the header detection.
  Review of samples found two regressions that the snapshots had frozen: article
  titles with outline markers ("3. Görev ve yetkileri", the Constitution and the
  Civil Code), and the closing articles of 83 documents typed as Geçici Madde.
  Both are fixed, with unit tests. The header now also takes the issuing body
  line and a title repeated under the fields. Second patch (1.5.6322). 46 golden
  snapshots. Status: 10,032 / 10,032 priority documents parsed, 0 crashes,
  10,032 lossless.
- Next: the other document types (Tüzük, Tebliğ, ...), checked the same way.
