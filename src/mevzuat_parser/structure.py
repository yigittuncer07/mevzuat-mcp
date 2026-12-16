"""Stage 2: find the legal structure in a list of blocks.

Every block of the document ends up in exactly one place:

    header      title lines and the number/date lines under them
    parts       in reading order, each either
                  Heading   KISIM / BÖLÜM / ... lines (or an unlabelled heading)
                  Segment   an article, the preamble, an annex or an editorial note
    footnotes   Word footnotes (always at the end of the page)

The rules are deliberately few. Each one looks at a block (and at most its
neighbours) and decides what it is:

1. Article start:   "MADDE 5 –", "Geçici Madde 2-", "Ek Madde 3 –", "Madde 17-18 – (Mülga...)"
2. Heading label:   "BİRİNCİ BÖLÜM", "KISIM II", ... followed by the heading's name
3. Article title:   the short line right before an article start ("Amaç")
4. Sub-heading:     short bold/centred/outline lines right before an article title
5. Annex / note:    after the first article, a line that starts an annex ("EK-1",
                    "(I) SAYILI CETVEL") or editorial notes (a "_____" line, the list
                    of amending laws)
Everything else is body text of whatever came before it.
"""

import re
from dataclasses import dataclass, field

from .extract import Block
from .text import fold, letters_only, without_footnote_refs

# ---------------------------------------------------------------------------
# Patterns. All are matched against fold(text): ASCII capitals, same length.
# ---------------------------------------------------------------------------

ARTICLE_START = re.compile(r"""
    (?P<prefix>(?:EK\s*GECICI|GECICI|EK|MUKERRER|MUVAKKAT)\s*)?
    MADDE\s*[-:.]?\s*
    (?P<number>\d+(?:\s*/\s*[A-Z](?![A-Z]))?)?             # 5   5/A
    (?:\s*(?:-|–|ILA|ILE|VE)\s*                              # range: 17-18, 11 ila 16
       (?P<last>\d+(?:\s*/\s*[A-Z](?![A-Z]))?)(?=\s*[-–—‒−(]))?
    \s*(?P<sep>[-–—‒−.:)(]|$)
""", re.X)

ARTICLE_KINDS = {
    "": "Madde",
    "EK": "Ek Madde",
    "GECICI": "Geçici Madde",
    "EKGECICI": "Ek Geçici Madde",
    "MUKERRER": "Mükerrer Madde",
    "MUVAKKAT": "Muvakkat Madde",
}

# Heading label words, from the largest unit to the smallest.
LABEL_LEVELS = {"KITAP": 1, "KISIM": 2, "BAP": 3, "BAB": 3, "BOLUM": 4, "FASIL": 5,
                "AYIRIM": 6, "AYRIM": 6, "ALT BOLUM": 6, "KESIM": 7}
_ORDINAL = r"(?:[A-Z]+(?:INCI|UNCU|NCI|NCU)\s*){1,2}|SON|ILK"
_WORD = "|".join(sorted(LABEL_LEVELS, key=len, reverse=True))
HEADING_LABEL = re.compile(rf"""
    (?:(?:{_ORDINAL})\s*(?P<word1>{_WORD})
      |(?P<word2>{_WORD})\s*[-–:.]?\s*(?:[IVXLC]+|\d+)(?![A-Z0-9]))
    \s*[-–:.]?\s*
""", re.X)

# "I. ", "A. ", "1. ", "a) " ... at the start of a Constitution-style outline title.
OUTLINE_MARKER = re.compile(r"(?P<marker>[IVX]+|[A-H]|\d+)\.\s")

# Lines of the header block: "Kanun Numarası : 5237", "Kabul Tarihi : 26/9/2004", ...
HEADER_FIELD = re.compile(r".{0,80}\b(TARIHI?|SAYISI?|NO|NUMARASI|TERTIBI?|CILDI?|CILT|SAYFA)\s*:")

# Start of the editorial end matter.
NOTE_START = re.compile(r"""
    _{5,}\s*$
  | .*(YURURLUGE\s*GIRIS\s*TARIHINI\s*GOSTEREN|EK\s*VE\s*DEGISIKLIK\s*GETIREN|DEGISIKLIK\s*YAPAN)
  | .*YAYIMLANDIGI\s*RESMI\s*GAZETE.{0,3}NIN\s*$
""", re.X)

# Start of an annex: "EK-1", "EK 2:", "EK (I)", "(I) SAYILI CETVEL", "CETVEL", "EK LİSTE".
ANNEX_START = re.compile(r"""
    \(?EK\s*[-–:(]?\s*[IVX\d]*\)?(\s*[-–:.]\s*|\s+|$)(?=.{0,150}$)
  | \(?[IVX\d]+\)?\s*SAYILI\s*(CETVEL|LISTE)
  | (CETVEL|LISTE)\s*[-–(]?\s*[IVX\d]*\)?\s*$
""", re.X)

# Sections of a law holding provisions of other laws that could not be merged into it.
UNMERGED_PROVISIONS = re.compile(r".*ISLENEMEYEN\s*HUKUMLER")


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass
class Heading:
    blocks: list            # the label line and the name lines
    level: int              # 1 = largest unit; unlabelled headings come after labelled ones
    label: str = ""         # "BİRİNCİ BÖLÜM" (empty for unlabelled headings)
    name: str = ""          # "Genel Hükümler"
    outline: str = ""       # for unlabelled headings: "I", "A", "1" or ""

    @property
    def text(self):
        return " ".join(b.text for b in self.blocks)


@dataclass
class Segment:
    kind: str                       # "article" | "preamble" | "text" | "annex" | "note"
    blocks: list = field(default_factory=list)
    article_kind: str = ""          # "Madde", "Geçici Madde", "Ek Madde", ...
    number: str = ""                # "5", "5/A", "17-18"
    title: str = ""                 # article title, or the annex/note's first line
    path: list = field(default_factory=list)   # Headings above this segment


@dataclass
class Document:
    header: list            # blocks
    parts: list             # Headings and Segments in reading order
    footnotes: list         # blocks

    @property
    def segments(self):
        return [p for p in self.parts if isinstance(p, Segment)]


# ---------------------------------------------------------------------------
# Single-block tests
# ---------------------------------------------------------------------------

def article_start(block):
    """(article_kind, number) if the block starts an article, else None."""
    if block.kind != "p":
        return None
    match = ARTICLE_START.match(fold(block.text))
    if not match or not (match.group("number") or match.group("prefix")):
        return None
    number = re.sub(r"\s+", "", match.group("number") or "")
    last = re.sub(r"\s+", "", match.group("last") or "")
    if last and _as_int(last) > _as_int(number):
        number = f"{number}-{last}"
    prefix = re.sub(r"\s+", "", match.group("prefix") or "")
    return ARTICLE_KINDS[prefix], number


def _as_int(number):
    return int(re.match(r"\d+", number).group()) if number and number[0].isdigit() else 0


def heading_label(block):
    """(level, label text, rest of the line) if the block starts with KISIM/BÖLÜM/..., else None."""
    if block.kind != "p" or len(block.text) > 250:
        return None
    folded = fold(block.text)
    match = HEADING_LABEL.match(folded)
    if not match:
        return None
    rest = block.text[match.end():].strip()
    if rest and not (block.bold or block.center):
        return None         # "Birinci bölümde sayılan ..." is body text
    word = re.sub(r"\s+", " ", match.group("word1") or match.group("word2"))
    return LABEL_LEVELS[word], block.text[:match.end()].strip(" -–:."), rest


def looks_like_title(block):
    """Short line without sentence or list punctuation at its end."""
    text = without_footnote_refs(block.text)
    if block.kind != "p" or not text or len(text) > 200:
        return False
    if re.match(r"\(?\d+\)|[a-zçğıöşü]\)", text):      # "(1) ...", "1) ...", "a) ..."
        return False
    return block.bold or not text.endswith((".", ";", ","))


def is_strong_line(block):
    """Bold, centred or outline-numbered: how sub-headings above a title look."""
    return block.bold or block.center or bool(OUTLINE_MARKER.match(block.text))


# ---------------------------------------------------------------------------
# The parser
# ---------------------------------------------------------------------------

def parse_structure(blocks, listing_title=""):
    footnotes = [b for b in blocks if b.footnote]
    body = [b for b in blocks if not b.footnote]

    starts = [article_start(b) for b in body]
    labels = [heading_label(b) for b in body]
    roles = _assign_roles(body, starts, labels)

    header_end = _header_end(body, roles, listing_title)
    parts = _build_parts(body, roles, starts, labels, header_end)
    return Document(header=body[:header_end], parts=parts, footnotes=footnotes)


def _assign_roles(body, starts, labels):
    """Give every block a role: start, label, name, title, subheading, annex, note, body."""
    n = len(body)
    roles = ["body"] * n
    for i in range(n):
        if starts[i]:
            roles[i] = "start"
        elif labels[i]:
            roles[i] = "label"

    # Heading names: the lines after a label, up to the article title.
    for i in range(n):
        if roles[i] != "label" or labels[i][2]:
            continue                            # name already on the label's line
        j = i + 1
        while j < n and roles[j] == "body" and looks_like_title(body[j]):
            next_is_start = j + 1 < n and roles[j + 1] == "start"
            if next_is_start and not body[j].center:
                break                           # that line is the first article's title
            roles[j] = "name"
            j += 1
            if not body[j - 1].center:
                break                           # only centred names run over several lines

    # Article titles and sub-headings: short lines right before an article start.
    for i in range(n):
        if roles[i] != "start":
            continue
        j = i - 1
        if j >= 0 and roles[j] == "body" and looks_like_title(body[j]):
            roles[j] = "title"
            j -= 1
            while j >= 0 and roles[j] == "body" and looks_like_title(body[j]) and is_strong_line(body[j]):
                roles[j] = "subheading"
                j -= 1

    # Annexes and notes, only once the articles have begun.
    seen_article = False
    for i in range(n):
        if roles[i] == "start":
            seen_article = True
        elif seen_article and roles[i] in ("body", "title", "subheading"):
            folded = fold(body[i].text)
            if NOTE_START.match(folded):
                roles[i] = "note"
            elif UNMERGED_PROVISIONS.match(folded) and body[i].kind == "p":
                roles[i] = "unmerged"
            elif body[i].kind == "p" and (body[i].bold or body[i].center) and ANNEX_START.match(folded):
                roles[i] = "annex"
    return roles


def _header_end(body, roles, listing_title):
    """Index of the first block after the header (title lines + number/date lines)."""
    wanted = letters_only(listing_title)
    i = 0
    while i < len(body) and roles[i] == "body":
        text = letters_only(body[i].text)
        if not text:
            pass                              # only footnote marks or symbols
        elif wanted.startswith(text):
            wanted = wanted[len(text):]
        elif HEADER_FIELD.match(fold(body[i].text)) and len(body[i].text) < 400:
            wanted = ""                       # title is over once the fields begin
        else:
            break
        i += 1
    return i


def _build_parts(body, roles, starts, labels, header_end):
    parts = []
    path = []                       # open Headings, largest unit first
    current = None                  # the Segment being filled
    pending = []                    # title / sub-heading blocks waiting for their article

    def open_segment(kind, **fields):
        nonlocal current
        current = Segment(kind, path=list(path), **fields)
        parts.append(current)
        return current

    def add_heading(heading):
        nonlocal current
        while path and path[-1].level >= heading.level:
            path.pop()
        path.append(heading)
        parts.append(heading)
        current = None

    i = header_end
    while i < len(body):
        block, role = body[i], roles[i]
        if role == "label":
            level, label, rest = labels[i]
            heading = Heading([block], level, label=label, name=rest)
            while i + 1 < len(body) and roles[i + 1] == "name":
                i += 1
                heading.blocks.append(body[i])
            heading.name = " ".join(filter(None, [rest] + [b.text for b in heading.blocks[1:]]))
            add_heading(heading)
        elif role == "unmerged":
            add_heading(Heading([block], level=0, name=block.text))
        elif role == "subheading":
            add_heading(_unlabelled_heading(block, path))
        elif role == "title":
            pending.append(block)
        elif role == "start":
            article_kind, number = starts[i]
            title = " ".join(without_footnote_refs(b.text) for b in pending)
            _close_outline_headings(path, title)
            open_segment("article", blocks=pending + [block], article_kind=article_kind,
                         number=number, title=title)
            pending = []
        elif role in ("annex", "note"):
            open_segment(role, blocks=[block], title=block.text)
        else:  # body text
            if current is None:
                seen_article = any(isinstance(p, Segment) and p.kind == "article" for p in parts)
                open_segment("text" if seen_article else "preamble")
            current.blocks.append(block)
        i += 1
    return parts


def _unlabelled_heading(block, path):
    """A sub-heading without KISIM/BÖLÜM: ranked below the labelled headings above it.

    Outline headings (I., A., 1.) close the open outline headings of the same or a
    smaller kind; any other unlabelled heading replaces the previous unlabelled one.
    """
    match = OUTLINE_MARKER.match(block.text)
    outline = _outline_kind(match.group("marker")) if match else ""
    base = max([h.level for h in path if h.label] + [0]) + 1
    rank = {"I": 1, "A": 2, "1": 3}.get(outline, 1)
    return Heading([block], level=base * 10 + rank, name=block.text, outline=outline)


def _outline_kind(marker):
    if marker.isdigit():
        return "1"
    return "I" if re.fullmatch(r"[IVX]+", marker) else "A"


def _close_outline_headings(path, title):
    """An article titled "V. ..." ends the open outline headings "IV. ...", "A. ...", ..."""
    match = OUTLINE_MARKER.match(title)
    if not match:
        return
    rank = {"I": 1, "A": 2, "1": 3}[_outline_kind(match.group("marker"))]
    while path and path[-1].outline and {"I": 1, "A": 2, "1": 3}[path[-1].outline] >= rank:
        path.pop()
