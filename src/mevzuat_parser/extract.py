"""Stage 1: turn a mevzuat.gov.tr HTML file into a flat list of clean text blocks.

The pages are (mostly) Microsoft Word "filtered HTML" wrapped in a few site
elements. This module knows nothing about legal structure: it only decides where
one line of text ends and the next begins, and cleans the text up.

A block is one paragraph, one table row, or one paragraph of a footnote.
"""

import re
import unicodedata
from dataclasses import dataclass

import lxml.html

# Elements whose text is never shown on the page.
INVISIBLE_TAGS = {"head", "title", "script", "style", "meta", "link", "noscript", "xml"}

# Elements that end the current block when they open and when they close.
BLOCK_TAGS = {
    "p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "dl", "dt", "dd",
    "blockquote", "center", "pre", "section", "article", "header", "footer",
    "address", "hr", "body", "html", "table", "tr", "td", "th", "br",
}

BOLD_TAGS = {"b", "strong", "h1", "h2", "h3", "h4", "h5", "h6"}

# Characters with no visible width that Word sprinkles into text.
INVISIBLE_CHARS = dict.fromkeys(map(ord, "­​‌‍‎‏⁠﻿"), None)

# Control characters other than whitespace (e.g. U+0013 left over from Word fields).
CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]")

TABLE_CELL_SEPARATOR = " | "


@dataclass
class Block:
    text: str
    kind: str = "p"          # "p" paragraph, "row" table row, "footnote" footnote paragraph
    bold: bool = False       # every letter in the block is bold
    center: bool = False     # the paragraph is centred
    footnote: str = ""       # for kind "footnote": the footnote's id, e.g. "ftn6"
    table: int = 0           # for kind "row": which table (1, 2, ...) of the page it is in
    article: tuple = None    # set only by a patch: (article kind, number) this block starts

    def __repr__(self):
        flags = "".join(f for f, on in (("B", self.bold), ("C", self.center)) if on)
        return f"<{self.kind}{':' + flags if flags else ''} {self.text[:70]!r}>"


def clean_text(text):
    """Collapse all whitespace to single spaces and drop invisible characters."""
    text = unicodedata.normalize("NFC", text).translate(INVISIBLE_CHARS)
    return re.sub(r"\s+", " ", CONTROL_CHARS.sub("", text)).strip()


def tag_of(element):
    """Lower-case tag name, or "" for comments and processing instructions."""
    return element.tag.lower() if isinstance(element.tag, str) else ""


def _style(element):
    return (element.get("style") or "").replace(" ", "").lower()


def is_bold(element):
    return tag_of(element) in BOLD_TAGS or "font-weight:bold" in _style(element)


def is_centered(element):
    return (element.get("align") or "").lower() == "center" or "text-align:center" in _style(element)


def footnote_id(element):
    """Word puts each footnote in <div id=ftn6> (or edn6 for endnotes)."""
    if tag_of(element) == "div" and re.fullmatch(r"(ftn|edn)\d+", element.get("id") or ""):
        return element.get("id")
    return ""


class _Walker:
    """Walks the element tree once, collecting text into blocks."""

    def __init__(self):
        self.blocks = []
        self.pieces = []        # (text, bold) pieces of the block being built
        self.center = False     # whether the block being built is centred
        self.footnote = ""      # id of the footnote we are inside, if any
        self.table_count = 0

    def flush(self):
        text = clean_text("".join(text for text, _ in self.pieces))
        if text:
            plain_letters = any(ch.isalnum() for piece, bold in self.pieces if not bold for ch in piece)
            self.blocks.append(Block(text, "footnote" if self.footnote else "p",
                                     bold=not plain_letters, center=self.center,
                                     footnote=self.footnote))
        self.pieces = []
        self.center = False

    def add_text(self, text, bold, center):
        if not text:
            return
        if not any(piece.strip() for piece, _ in self.pieces):
            self.center = center    # a block is centred if its first text is
        self.pieces.append((text, bold))

    def walk(self, element, bold=False, center=False):
        tag = tag_of(element)
        if not tag or tag in INVISIBLE_TAGS:
            return
        if tag == "table":
            self.flush()
            self.add_table(element)
            return
        bold = bold or is_bold(element)
        center = center or is_centered(element)
        footnote = footnote_id(element)
        if tag in BLOCK_TAGS:
            self.flush()
        if footnote:
            self.footnote = footnote
        self.add_text(element.text, bold, center)
        for child in element:
            self.walk(child, bold, center)
            self.add_text(child.tail, bold, center)
        if tag in BLOCK_TAGS:
            self.flush()
        if footnote:
            self.footnote = ""

    def add_table(self, table):
        """A data row becomes one block, its cells joined with " | ".

        Many pages wrap the whole document (or parts of it) in a table used only
        for layout. A row with at most one non-empty cell is such a row: its cell
        is read as ordinary paragraphs.
        """
        counted = False
        for row in table.iter("tr"):
            if _closest_table(row) is not table:
                continue
            cells = [cell for cell in row if tag_of(cell) in ("td", "th")]
            texts = [clean_text(cell_text(cell)) for cell in cells]
            if sum(1 for t in texts if t) <= 1:
                for cell in cells:
                    self.walk(cell)
                continue
            if not counted:
                self.table_count += 1
                counted = True
            self.blocks.append(Block(TABLE_CELL_SEPARATOR.join(t for t in texts if t), "row",
                                     footnote=self.footnote, table=self.table_count))


def _closest_table(element):
    parent = element.getparent()
    while parent is not None and tag_of(parent) != "table":
        parent = parent.getparent()
    return parent


def cell_text(element):
    """All visible text under an element; block elements are separated by spaces."""
    parts = [element.text or ""]
    for child in element:
        tag = tag_of(child)
        if tag and tag not in INVISIBLE_TAGS:
            separator = " " if tag in BLOCK_TAGS else ""
            parts += [separator, cell_text(child), separator]
        parts.append(child.tail or "")
    return "".join(parts)


def parse_html(raw_bytes):
    html = raw_bytes.decode("utf-8")
    # Some pages had their markup case-converted the Turkish way: <DIV> became <dıv>.
    # libxml2 drops everything after such a tag, so spell tag names in ASCII first.
    html = re.sub(r"<(/?)([A-Za-zıİ]+)", lambda m: "<" + m.group(1) + m.group(2).replace("ı", "i").replace("İ", "I"), html)
    return lxml.html.document_fromstring(html)


def extract_blocks(raw_bytes):
    walker = _Walker()
    walker.walk(parse_html(raw_bytes))
    walker.flush()
    return walker.blocks
