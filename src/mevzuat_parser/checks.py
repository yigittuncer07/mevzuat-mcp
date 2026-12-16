"""Checks run on every parsed document.

`lossless` is the hard guarantee: the output holds exactly the visible text of
the source, in order. The other checks look for signs of a wrong structure
(missed article starts, numbers out of order, ...). They are heuristics: a hit is
something to look at, not always a bug.
"""

import re
import unicodedata

from .extract import INVISIBLE_CHARS, Block, visible_text
from .structure import ARTICLE_START, article_start
from .text import fold

# Everything that is not content: whitespace (incl. no-break spaces), invisible
# characters, and the " | " the parser puts between table cells.
_NOISE = re.compile(r"[\s|]+")


def normalize(text):
    text = unicodedata.normalize("NFC", text).translate(INVISIBLE_CHARS)
    return _NOISE.sub("", text)


def reconstruct(record):
    """The record's text in source order: header, headings and chunks, footnotes."""
    parts = [record["header"]]
    headings = list(record["headings"])
    for index, chunk in enumerate(record["chunks"]):
        parts += [h["text"] for h in headings if h["before_chunk"] == index]
        parts.append(chunk["text"])
    parts += [h["text"] for h in headings if h["before_chunk"] == len(record["chunks"])]
    parts += [note["text"] for note in record["footnotes"]]
    return "\n".join(parts)


def lossless(record, raw_bytes):
    """None if the output text equals the source text, else a description of the first difference."""
    source = normalize(visible_text(raw_bytes))
    output = normalize(reconstruct(record))
    if source == output:
        return None
    at = next((i for i, (a, b) in enumerate(zip(source, output)) if a != b), min(len(source), len(output)))
    return (f"source {len(source)} chars, output {len(output)} chars; first difference at {at}: "
            f"source …{source[max(0, at - 40):at + 40]!r} vs output …{output[max(0, at - 40):at + 40]!r}")


# --- structure heuristics ----------------------------------------------------

LOOSE_ARTICLE_START = re.compile(r"(?:(?:EK\s*)?GECICI\s*|EK\s*)?MADDE\s*[-:]?\s*\d+(?!\s*(?:INCI|NCI|UNCU|NCU|'))")


def _number_key(number):
    """'5' -> (5, ''), '5/A' -> (5, 'A'), '17-18' -> (17, '')."""
    match = re.match(r"(\d+)(?:/([A-Z]+))?", fold(number or ""))
    return (int(match.group(1)), match.group(2) or "") if match else None


def structure_issues(record):
    """List of (code, chunk id or "", detail) for things that look wrong."""
    issues = []
    articles = [c for c in record["chunks"] if c["kind"] == "article"]
    if not articles:
        issues.append(("no_articles", "", f"{len(record['chunks'])} non-article chunks"))
    if not record["header"]:
        issues.append(("no_header", "", ""))

    last = {}                                   # (article kind, unmerged section) -> number key
    for chunk in articles:
        # Provisions of other laws ("... İŞLENEMEYEN HÜKÜMLER") restart the numbering.
        section = next((p for p in chunk["path"] if "ISLENEMEYEN" in fold(p)), "")
        key = _number_key(chunk["number"])
        seq = (chunk["article_kind"], section)
        if key and seq in last and key <= last[seq]:
            issues.append(("number_order", chunk["id"], f"{chunk['article_kind']} {chunk['number']} after {last[seq]}"))
        if key:
            last[seq] = key

        lines = chunk["text"].split("\n")
        start = next(i for i, line in enumerate(lines) if article_start(Block(line)))
        for line in lines[start + 1:]:
            if LOOSE_ARTICLE_START.match(fold(line)):
                issues.append(("missed_start", chunk["id"], line[:100]))
        after_label = lines[start][ARTICLE_START.match(fold(lines[start])).end():]
        if not (after_label.strip() or lines[start + 1:]):
            issues.append(("empty_article", chunk["id"], lines[start][:80]))
        if len(chunk["title"]) > 150 or chunk["title"].endswith("."):
            issues.append(("odd_title", chunk["id"], chunk["title"][:100]))

    for heading in record["headings"]:
        if len(heading["name"]) > 200:
            issues.append(("long_heading", "", heading["text"][:100]))
    for chunk in record["chunks"]:
        if chunk["kind"] in ("text", "preamble") and len(chunk["text"]) > 3000:
            issues.append((f"large_{chunk['kind']}", chunk["id"], chunk["text"][:80]))
    return issues

