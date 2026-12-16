"""Checks run on every parsed document.

`lossless` is the hard guarantee: the output holds exactly the visible text of
the source, in order. The other checks look for signs of a wrong structure
(missed article starts, numbers out of order, ...). They are heuristics: a hit is
something to look at, not always a bug.
"""

import hashlib
import html
import re
import unicodedata

from .extract import CONTROL_CHARS, INVISIBLE_CHARS, Block
from .structure import ARTICLE_START, article_start
from .text import fold

# Everything that is not content: whitespace (incl. no-break spaces), invisible
# characters, and the " | " the parser puts between table cells.
_NOISE = re.compile(r"[\s|]+")


def normalize(text):
    text = unicodedata.normalize("NFC", text).translate(INVISIBLE_CHARS)
    return _NOISE.sub("", CONTROL_CHARS.sub("", text))


def source_text(raw_bytes):
    """All text of the page, by plain tag stripping: deliberately not using lxml, so a
    parsing problem (text lxml drops) shows up as a difference instead of hiding."""
    text = raw_bytes.decode("utf-8")
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"(?is)<(script|style|head|title|xml)\b.*?</\1\s*>", " ", text)
    text = re.sub(r"(?s)<[^>]*>", " ", text)
    return html.unescape(text)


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
    source = normalize(source_text(raw_bytes))
    output = normalize(reconstruct(record))
    if source == output:
        return None
    at = next((i for i, (a, b) in enumerate(zip(source, output)) if a != b), min(len(source), len(output)))
    return (f"source {len(source)} chars, output {len(output)} chars; first difference at {at}: "
            f"source …{source[max(0, at - 40):at + 40]!r} vs output …{output[max(0, at - 40):at + 40]!r}")


# --- structure heuristics ----------------------------------------------------

LOOSE_ARTICLE_START = re.compile(r"(?:(?:EK\s*)?GECICI\s*|EK\s*)?MADDE\s*[-:]?\s*\d+(?![\dA-Z]|\s*(?:INCI|NCI|UNCU|NCU|['’]))")


TURKISH_ALPHABET = "ABCÇDEFGĞHIİJKLMNOÖPRSŞTUÜVWXYZ"


def _number_key(number):
    """'5' -> (5, -1), '5/A' -> (5, 0), '5/Ç' -> (5, 3), '17-18' -> (17, -1)."""
    match = re.match(r"(\d+)\s*/?\s*([^\W\d_])?", number or "")
    if not match:
        return None
    letter = (match.group(2) or "").replace("i", "İ").replace("ı", "I").upper()
    return int(match.group(1)), TURKISH_ALPHABET.find(letter) if letter else -1


def structure_issues(record):
    """List of (code, chunk id or "", detail) for things that look wrong."""
    issues = []
    articles = [c for c in record["chunks"] if c["kind"] == "article"]
    if not articles:
        issues.append(("no_articles", "", f"{len(record['chunks'])} non-article chunks"))
    if not record["header"]:
        issues.append(("no_header", "", ""))
    for chunk in record["chunks"]:
        document = chunk["document"]
        missing = [k for k in ("id", "type", "type_name", "number", "title") if not document.get(k)]
        missing += [] if document["dates"].get("resmi_gazete") else ["resmi_gazete"]
        missing += [] if chunk["kind"] != "article" or chunk["article_kind"] else ["article_kind"]
        if missing:
            issues.append(("missing_context", chunk["id"], ", ".join(missing)))

    # Numbers rise within each kind of article. They may restart at 1 after a heading
    # (CBK 1 numbers the temporary articles of each ministry's chapter from 1), and
    # restart for every law quoted in an "... İŞLENEMEYEN HÜKÜMLER" section.
    last, last_heading = {}, {}                 # sequence -> last number key / headings seen then
    seen_headings, section = 0, 0               # section: index of the open unmerged/source heading
    headings = {}
    for number, heading in enumerate(record["headings"], 1):
        headings.setdefault(heading["before_chunk"], []).append((number, heading))
    for index, chunk in enumerate(record["chunks"]):
        for number, heading in headings.get(index, []):
            seen_headings += 1
            if heading["kind"] in ("unmerged", "source", "annex"):
                section = number
        if chunk["kind"] != "article":
            continue
        seq = (chunk["article_kind"], section)
        key = _number_key(chunk["number"])
        restart = key and key[0] == 1 and last_heading.get(seq, seen_headings) < seen_headings
        if key and seq in last and key <= last[seq] and not restart and not section:
            issues.append(("number_order", chunk["id"], f"{chunk['article_kind']} {chunk['number']} after {last[seq]}"))
        if key:
            last[seq], last_heading[seq] = key, seen_headings

    for chunk in articles:
        lines = chunk["text"].split("\n")
        # The start line; for an article start forced by a patch, the line after the title.
        start = next((i for i, line in enumerate(lines) if article_start(Block(line))),
                     1 if chunk["title"] else 0)
        for line in lines[start + 1:]:
            if LOOSE_ARTICLE_START.match(fold(line)) and " | " not in line:
                issues.append(("missed_start", chunk["id"], line[:100]))
        label = ARTICLE_START.match(fold(lines[start]))
        after_label = lines[start][label.end():] if label else lines[start]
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



# --- golden snapshots ----------------------------------------------------------

def snapshot(record):
    """A compact, readable summary of a parsed document for the golden tests.

    Every chunk keeps its place, kind, number, title and path, plus a hash of its
    text, so any change in how the text is cut shows up as a diff."""
    def digest(text):
        return hashlib.sha1(text.encode()).hexdigest()[:12]

    return {
        "id": record["id"],
        "header": record["header"],
        "headings": [f"{h['before_chunk']} [{h['level']}] {h['kind']}: {h['text']}" for h in record["headings"]],
        "footnotes": [f"{n['id']} {digest(n['text'])}" for n in record["footnotes"]],
        "chunks": [{"id": c["id"], "kind": c["kind"], "article_kind": c["article_kind"], "number": c["number"],
                    "title": c["title"], "status": c["status"], "path": c["path"], "footnotes": [n["id"] for n in c["footnotes"]],
                    "text": f"{len(c['text'])} {digest(c['text'])} {c['text'][:80]}"}
                   for c in record["chunks"]],
    }
