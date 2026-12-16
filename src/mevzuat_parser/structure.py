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

import difflib
import re
from dataclasses import dataclass, field

from .extract import Block
from .text import fold, letters_only, without_footnote_refs

# ---------------------------------------------------------------------------
# Patterns. All are matched against fold(text): ASCII capitals, same length.
# ---------------------------------------------------------------------------

ARTICLE_START = re.compile(r"""
    (?P<prefix>(?:EK\s*GECICI|GECICI|EK|MUKERRER|MUVAKKAT)\s*)?
    MAD+E\s*[-:.]?\s*                                        # (MADE, MADDDE: typos)
    (?P<number>(?:\d[\dL]*|L[\dL]*)                        # 5  (l, 4l7: the letter l typed for 1)
               (?:\s*/\s*[A-Z]{1,2}|[A-Z])?(?![A-Z]))?     # 5/A  792/AA  25a
    (?:(?:\s*(?:-|–|ILA|ILE|VE|,)\s*                         # range: 17-18, 11 ila 16, 60, 61, 62
       (?P<last>\d+(?:\s*/\s*[A-Z]{1,2}(?![A-Z]))?))+(?=\s*[-–—‒−(]))?
    (?:\s*\[\d+\])*                                         # footnote marks: "Madde 15[14] –"
    (?:\s*(?P<sep>[-–—‒−‑‐:)(,_]|\.(?!\d))|(?P<space>\s+)|\s*$) # not "Madde 2.9.2" (a section number)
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
    (?:(?:{_ORDINAL}|(?:[IVXLC]+|\d+)\.?)\s*(?P<word1>{_WORD})
      |(?P<word2>{_WORD})\s*[-–:.]?\s*(?:[IVXLC]+|\d+)(?![A-Z0-9]))
    \s*[-–:.]?\s*
""", re.X)

# "I. ", "A. ", "1. ", "II – " at the start of an outline (sub-)heading or title.
OUTLINE_MARKER = re.compile(r"(?P<marker>[IVX]+|[A-H]|\d+)\.\s|(?P<roman>[IVX]+)\s*[-–]\s")
# "(1) ", "1) ", "a) ", "1 - ", "A – ": a list item, never a title or heading.
LIST_ITEM = re.compile(r"\(?\d+\)|[a-zçğıöşü]\)|\d+\s*[-–]\s|[A-H]\s*[-–]\s")

# Lines of the header block: "Kanun Numarası : 5237", "Kabul Tarihi : 26/9/2004", ...
HEADER_FIELD = re.compile(r".{0,80}\b(TARIHI?|SAYISI?|NO|NUMARASI|TERTIBI?|CILDI?|CILT|SAYFA)\s*:")

# Start of the editorial end matter.
NOTE_START = re.compile(r"_{5,}\s*$")
# The title of the list of amending acts (on a bold or centred line, or a table's first row).
NOTE_TITLE = re.compile(r"""
    .*(YURURLUGE\s*GIRIS\s*TARIHINI\s*GOSTEREN|EK\s*VE\s*DEGISIKLIK\s*GETIREN|DEGISIKLIK\s*YAPAN|^DEGISTIREN\s)
  | .*YAYIMLANDIGI\s*RESMI\s*GAZETE.{0,3}NIN\s*$
""", re.X)

# Start of an annex: "EK-1", "EK 2:", "EK (I)", "EK", "EK LİSTE", "(I) SAYILI CETVEL",
# "CETVEL", "Eki için tıklayınız" (a link to the annex). Not "Ek ödeme" (an article title)
# and not "(Ek:2/12/1999-99/13749 K.)" (an amendment note).
ANNEX_START = re.compile(r"""
    \(?EK\s*(?:[-–:]?\s*(?:\(?[IVX]+\)|[IVX]+(?![A-Z])|\d+(?!\d|\s*[/.]\s*\d))|\s*[-–:.]?\s*$|\s+(?:LISTE|CETVEL))
  | EKI\s+ICIN\s+TIKLAYINIZ
  | EKLER\s*:?\s*$
  | \(?[IVX\d]+\)?\s*SAYILI\s.{0,60}?(CETVEL|LISTE)
  | (CETVEL|LISTE)\s*[-–(]?\s*[IVX\d]*\)?\s*$
""", re.X)

# "GEÇİCİ MADDELER": a line saying the articles after it are temporary ones.
KIND_HEADING = re.compile(r"(GECICI|MUVAKKAT|EK)\s*(MADDE(LER)?|HUKUMLER?)\W*$")

# Body text announcing quoted provisions: "... aşağıdaki şekilde değiştirilmiştir."
QUOTE_CUE = re.compile(r".*(ASAGIDAKI\s*SEKILDE.*|DEGISTIRILMISTIR|EKLENMISTIR|DUZENLENMISTIR|ILAVE\s*EDILMISTIR)\W*$")

# Sections of a law holding provisions of other laws that could not be merged into it,
# and inside them the line naming the law each provision comes from.
UNMERGED_PROVISIONS = re.compile(r".*ISLENE?M[EI]YEN\s*(HUKUM|GECICI|MADDE|$)")
SOURCE_LAW = re.compile(r"\W*(\d+\s*[-–.)]\s*)?\d+\s*[/.]\s*\d+\s*[/.]\s*\d+\s*TARIH.{0,250}SAYILI")
# A source line outside such a section must also say what it introduces: "... maddesi:".
SOURCE_LAW_END = re.compile(r".*(MADDE(SI|LERI)|HUKMU|HUKUMLERI)(DIR|DUR)?\s*(\[\d+\])*\s*[:.]?\s*(\[\d+\])*$")


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass
class Heading:
    blocks: list            # the label line and the name lines
    level: int              # 1 = largest unit; unlabelled headings come after labelled ones
    kind: str = "label"     # "label" KISIM/BÖLÜM..., "subheading" unlabelled,
                            # "unmerged" an "... İŞLENEMEYEN HÜKÜMLER" section,
                            # "source" the law a provision in such a section comes from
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
    if block.article:                       # forced by a patch
        return block.article
    if block.kind != "p":
        return None
    match = ARTICLE_START.match(fold(block.text))
    if not match or not (match.group("number") or match.group("prefix")):
        return None
    rest = block.text[match.end():]
    prefix = re.sub(r"\s+", "", match.group("prefix") or "")
    if match.group("space") and not (rest[:1].isupper() or rest[:1] in "\"“(" and rest):
        # No dash after the number ("MADDE 428 İşyerinin ..."): only if a new sentence
        # starts there; "Madde 13'de ..." and "Madde 5 hükmü ..." are body text.
        # "GEÇİCİ MADDE- 2925 sayılı ..." is a temporary article without a number.
        return (ARTICLE_KINDS[prefix], "") if prefix else None
    if match.group("sep") == "-" and re.match(r"[a-zçğıöşü](\d|\s|['’]|/)", rest) \
            and not block.text[match.start("sep") - 1].isspace():
        return None                         # "Madde 21-b ila ...", "Madde 10-c6.1'deki": references
    # Numbers are read from the original text: fold() turns "308/Ç" into "308/C".
    number = re.sub(r"\s+", "", block.text[match.start("number"):match.end("number")])
    digits = re.match(r"[\dlL]*", number).group()
    number = digits.replace("l", "1").replace("L", "1") + number[len(digits):]   # "l5", "4l7"
    last = re.sub(r"\s+", "", block.text[match.start("last"):match.end("last")])
    if last and _as_int(last) > _as_int(number):
        number = f"{number}-{last}"
    return ARTICLE_KINDS[prefix], number


def _as_int(number):
    """First number: '5/A' -> 5, '17-18' -> 17."""
    return int(re.match(r"\d+", number).group()) if number and number[0].isdigit() else 0


def _last_int(number):
    """Last number: '17-18' -> 18, '5/A' -> 5."""
    return _as_int(number.split("-")[-1]) if number else 0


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
    """A short phrase: not a list item, not one or more sentences.

    Bold lines may end with punctuation ("Kanunun şümulü:"); a line ending in a
    period is a title only if it is a few words ("Birim Arşivi İşlemleri.")."""
    text = without_footnote_refs(block.text)
    if block.kind != "p" or not text or len(text) > 200 or LIST_ITEM.match(text) or text[0] in "“\"‘'":
        return False
    if re.search(r"[a-zçğıöşü][.!?]\s+[A-ZÇĞİÖŞÜ]", text):      # two sentences (not "3. Görev", "T.C. Emekli")
        return False
    if re.search(r"\.\d{0,3}$", text) and len(text.split()) > 6:  # a sentence ("... yapılır.8": unbracketed note mark)
        return False
    return block.bold or not text.endswith((".", ";", ","))


def looks_like_name(block):
    """A line of a heading's name: short, not a list item, not a sentence.

    Long names run over several lines, and a line may end with a comma."""
    text = without_footnote_refs(block.text)
    return (block.kind == "p" and 0 < len(text) <= 200 and not text.endswith((".", ";", ":"))
            and not LIST_ITEM.match(text) and not OUTLINE_MARKER.match(text)
            and not re.match(r"(EK\s*|GECICI\s*)*MADDE\s*[L\d]", fold(text)))


def is_strong_line(block):
    """Bold, centred or outline-numbered: how sub-headings above a title look.

    A line in parentheses is an amendment note ("(Mülga fıkra: ...)"), never a heading."""
    if block.text.startswith("("):
        return False
    return block.bold or block.center or bool(OUTLINE_MARKER.match(block.text))


# ---------------------------------------------------------------------------
# The parser
# ---------------------------------------------------------------------------

def parse_structure(blocks, listing_title=""):
    # Word puts the footnotes at the end of the page. A few pages put only a
    # footnote's number in the footnote container, with its text after it as an
    # ordinary paragraph: such stray footnote blocks stay where they are.
    end = len(blocks)
    while end and blocks[end - 1].footnote:
        end -= 1
    body, footnotes = blocks[:end], blocks[end:]

    starts = [article_start(b) for b in body]
    labels = [heading_label(b) for b in body]
    header_end = _header_end(body, starts, labels, listing_title)
    roles = _assign_roles(body, starts, labels, header_end)
    parts = _build_parts(body, roles, starts, labels, header_end)
    return Document(header=body[:header_end], parts=parts, footnotes=footnotes)


def _assign_roles(body, starts, labels, first):
    """Give every block from `first` on a role:

        start, label, name (of a heading), title (of an article), subheading,
        annex, note, unmerged, source, kind (a "GEÇİCİ MADDELER" line) or body.
    """
    n = len(body)
    roles = ["header"] * first + ["body"] * (n - first)
    for i in range(first, n):
        if starts[i]:
            roles[i] = "start"
        elif labels[i]:
            roles[i] = "label"
    in_annex = _mark_end_matter(body, roles)
    _unmark_quoted_articles(body, roles, starts)

    # Heading names: the short lines after a label, up to the first article's title.
    # Inside an annex, KISIM/BÖLÜM lines belong to forms and tables, not headings;
    # unless articles follow (an annex written as articles).
    for i in range(n):
        if roles[i] != "label":
            continue
        if in_annex[i] and "start" not in roles[i + 1:i + 5]:
            roles[i] = "body"
            continue
        j = i + 1
        while j < n and j <= i + 3 and roles[j] == "body" and looks_like_name(body[j]):
            next_is_start = j + 1 < n and roles[j + 1] == "start"
            if next_is_start and not body[j].center and looks_like_title(body[j]):
                break                           # that line is the first article's title
            roles[j] = "name"
            j += 1

    # Article titles and sub-headings: short lines right before an article start.
    for i in range(n):
        if roles[i] != "start":
            continue
        j = i - 1
        if j >= 0 and roles[j] == "body" and looks_like_title(body[j]):
            roles[j] = "kind" if KIND_HEADING.match(fold(body[j].text)) else "title"
            j -= 1
            while j >= 0 and roles[j] == "body" and not in_annex[j] and looks_like_title(body[j]) \
                    and is_strong_line(body[j]):
                roles[j] = "kind" if KIND_HEADING.match(fold(body[j].text)) else "subheading"
                j -= 1
    return roles


def _mark_end_matter(body, roles):
    """Mark annexes, editorial notes and unmerged provisions (only after the first article).

    Returns, for every block, whether it lies inside an annex or note (from its first
    line up to the next article start).
    """
    n = len(body)
    in_annex = [False] * n
    seen_article = in_unmerged = in_note = inside = False
    for i in range(n):
        if roles[i] == "start":
            seen_article, in_note, inside = True, False, False
            continue
        if not seen_article or roles[i] not in ("body", "label"):
            in_annex[i] = inside
            continue
        block, folded = body[i], fold(body[i].text)
        short_line = block.kind == "p" and len(folded) < 300
        if NOTE_START.match(folded) or (not in_note and _is_note_title(block, body[i - 1])):
            roles[i] = "note"
            in_unmerged, in_note, inside = False, True, True
        elif short_line and UNMERGED_PROVISIONS.match(folded) and (block.bold or block.center or block.text.isupper()):
            roles[i] = "unmerged"
            in_unmerged, in_note, inside = True, False, False
            if i + 1 < n and re.match(r"(HUKUM|GECICI|MADDE)", fold(body[i + 1].text)):
                roles[i + 1] = "name"           # heading broken over two lines
            previous = body[i - 1]
            if roles[i - 1] == "body" and previous.text.isupper() and (previous.bold or previous.center) \
                    and "TARIH" in fold(previous.text) and not SOURCE_LAW.match(folded):
                roles[i - 1], roles[i] = "unmerged", "name"     # "... TARİHLİ VE ... SAYILI" on the line above
        elif short_line and SOURCE_LAW.match(folded) and (in_unmerged or SOURCE_LAW_END.match(folded)):
            roles[i] = "source"
        elif short_line and (block.bold or block.center) and ANNEX_START.match(folded):
            roles[i] = "annex"
            in_unmerged, in_note, inside = False, False, True
        in_annex[i] = inside
    return in_annex


def _is_note_title(block, previous):
    if len(block.text) > 300 or LIST_ITEM.match(block.text) or not NOTE_TITLE.match(fold(block.text)):
        return False
    first_row = block.kind == "row" and not (previous.kind == "row" and previous.table == block.table)
    return block.bold or block.center or first_row


def _unmark_quoted_articles(body, roles, starts):
    """Amending laws quote the new text of other laws' articles without quotation marks:

        Madde 2 – 3257 sayılı Kanunun 10 uncu maddesi aşağıdaki şekilde değiştirilmiştir.
        Madde 10 – Sinema sanayi ...          <- part of Madde 2, not an article
        Madde 3 – ...

    An article start that does not continue the numbering, right after body text that
    announces new text, is such a quotation; so is every start after it until the
    numbering continues.
    """
    last = {}                   # article kind -> number of the last real article
    quoting = False
    for i in range(len(body)):
        if roles[i] != "start":
            if roles[i] not in ("body",):
                quoting = False             # headings, annexes, ... end a quotation
            continue
        kind, number = starts[i]
        value = _as_int(number) if number else None
        expected = (kind not in last and value in (None, 1)) or \
                   (kind in last and value is not None and last[kind] <= value <= last[kind] + 1)
        if quoting and not expected:
            roles[i] = "body"
            continue
        quoting = False
        previous = _previous_text_line(body, roles, i)
        plausible = kind not in last or value is None or last[kind] <= value <= last[kind] + 2
        if not plausible and previous is not None and QUOTE_CUE.match(fold(previous.text)):
            roles[i] = "body"
            quoting = True
            continue
        if value is not None:
            last[kind] = _last_int(number)


def _previous_text_line(body, roles, i):
    """The text line before an article start (skipping one title-like line), or None."""
    for j in (i - 1, i - 2):
        if j < 0 or roles[j] not in ("body", "start"):
            return None
        if j == i - 1 and looks_like_title(body[j]) and j - 1 >= 0 and roles[j - 1] == "body":
            continue
        return body[j]
    return None


def _header_end(body, starts, labels, listing_title):
    """Index of the first block after the header.

    The header is the document's title (matched loosely against the listing title,
    since the page and the listing differ in spelling and line breaks), the
    number/date lines under it (some pages repeat the title under them), the
    issuing body above it ("Gaziosmanpaşa Üniversitesinden:"), and stray marks
    such as "(1)" between them. Where the page's title differs from the
    listing's, it is the capitalised lines before the first heading or article.
    """
    wanted = letters_only(listing_title)
    consumed = 0
    after_fields = False
    i = 0
    while i < len(body) and not starts[i] and not labels[i]:
        text = letters_only(body[i].text)
        before_article = i + 1 < len(body) and starts[i + 1]
        completes_title = consumed + len(text) >= 0.8 * len(wanted)   # so not an article title
        if len(text) <= 2:
            pass                              # only footnote marks or symbols
        elif i == 0 and re.search(r"(DEN|DAN|TEN|TAN)\s*:$", fold(body[i].text)) and len(text) < 80:
            pass                              # the issuing body
        elif HEADER_FIELD.match(fold(body[i].text)) and len(body[i].text) < 400:
            consumed, after_fields = len(wanted), True    # the title is over once the fields begin
        elif consumed < len(wanted) and (completes_title or not before_article) and _part_of(text, wanted):
            consumed += len(text)
        elif after_fields and body[i].text.isupper() and not before_article and _part_of(text, wanted):
            pass                              # the title repeated under the fields
        else:
            break
        i += 1
    if consumed:
        return i
    i = 0
    while i < min(len(body), 4) and not starts[i] and not labels[i] and body[i].kind == "p" \
            and body[i].text.isupper() and len(body[i].text) < 300:
        i += 1
    return i if sum(len(letters_only(b.text)) for b in body[:i]) >= 15 else 0


def _part_of(text, title):
    """Whether `text` (letters only) is, give or take a few letters, a piece of `title`."""
    if len(text) < 6:
        return False
    if text in title:
        return True
    matcher = difflib.SequenceMatcher(None, text, title, autojunk=False)
    return sum(m.size for m in matcher.get_matching_blocks()) >= 0.85 * len(text)


def _build_parts(body, roles, starts, labels, header_end):
    parts = []
    path = []                       # open Headings, largest unit first
    current = None                  # the Segment being filled
    pending = []                    # title / sub-heading blocks waiting for their article
    last_regular = 0                # highest regular article number so far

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
            heading = Heading([block], level=0, kind="unmerged")
            while i + 1 < len(body) and roles[i + 1] == "name":
                i += 1
                heading.blocks.append(body[i])
            heading.name = heading.text
            add_heading(heading)
        elif role == "source":
            add_heading(Heading([block], level=1, kind="source", name=block.text))
        elif role in ("subheading", "kind"):
            add_heading(_unlabelled_heading(block, path))
        elif role == "title":
            pending.append(block)
        elif role == "start":
            article_kind, number = starts[i]
            under_temporary = any(KIND_HEADING.match(fold(h.text)) and "GECICI" in fold(h.text)
                                  or "MUVAKKAT" in fold(h.text) for h in path if h.kind == "subheading")
            if article_kind == "Madde" and under_temporary and _as_int(number) <= last_regular:
                article_kind = "Geçici Madde"   # "MADDE 1" under a "GEÇİCİ MADDELER" line
            elif article_kind == "Madde":       # (not "MADDE 34" continuing the regular articles)
                last_regular = max(last_regular, _last_int(number))
            title = " ".join(without_footnote_refs(b.text) for b in pending)
            _close_outline_headings(path, title)
            open_segment("article", blocks=pending + [block], article_kind=article_kind,
                         number=number, title=title)
            pending = []
        elif role == "annex":
            # An annex is a top-level section: its text, and any articles it has, sit under it.
            heading = Heading([block], level=0, kind="annex", label=block.text)
            if i + 1 < len(body) and roles[i + 1] == "body" and looks_like_name(body[i + 1]) \
                    and (body[i + 1].bold or body[i + 1].center):
                i += 1
                heading.blocks.append(body[i])
                heading.name = body[i].text
            add_heading(heading)
        elif role == "note":
            open_segment("note", blocks=[block], title=block.text)
            current.path = []               # editorial notes belong to the whole document
        else:  # body text
            if current is None:
                annex = next((h for h in reversed(path) if h.kind == "annex"), None)
                seen_article = any(isinstance(p, Segment) and p.kind == "article" for p in parts)
                if annex:
                    open_segment("annex", title=annex.text)
                else:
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
    outline = _outline_kind(match.group("marker") or match.group("roman")) if match else ""
    base = max([h.level for h in path if h.label] + [0]) + 1
    rank = {"I": 1, "A": 2, "1": 3}.get(outline, 1)
    return Heading([block], level=base * 10 + rank, kind="subheading", name=block.text, outline=outline)


def _outline_kind(marker):
    if marker.isdigit():
        return "1"
    return "I" if re.fullmatch(r"[IVX]+", marker) else "A"


def _close_outline_headings(path, title):
    """An article titled "V. ..." ends the open outline headings "IV. ...", "A. ...", ..."""
    match = OUTLINE_MARKER.match(title)
    if not match:
        return
    rank = {"I": 1, "A": 2, "1": 3}[_outline_kind(match.group("marker") or match.group("roman"))]
    while path and path[-1].outline and {"I": 1, "A": 2, "1": 3}[path[-1].outline] >= rank:
        path.pop()
