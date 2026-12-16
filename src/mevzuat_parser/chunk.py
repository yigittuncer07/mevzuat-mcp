"""Stage 3: turn a parsed Document into the output record: document metadata + chunks.

Output (one JSON object per document):

    {
      "id", "type", "type_name", "number", "title", "dates": {...}, "url",
      "header":    verbatim title and number/date lines,
      "headings":  [{"text", "kind", "label", "name", "level", "before_chunk"}],
      "footnotes": [{"id", "text"}],
      "chunks":    [chunk, ...]
    }

Each chunk carries its own context, so it can be read on its own:

    {
      "id":           "1.5.2709/madde-21",
      "kind":         "article" | "preamble" | "text" | "annex" | "note",
      "article_kind": "Madde" | "Ek Madde" | "Geçici Madde" | "Ek Geçici Madde" | ...,
      "number":       "21",
      "title":        "B. Konut dokunulmazlığı",
      "status":       None | "repealed" | "annulled" | "merged"   (see article_status),
      "path":         ["İKİNCİ KISIM: Temel Haklar ve Ödevler", ...],
      "text":         the verbatim lines of the chunk, joined with newlines,
      "footnotes":    copies of the footnotes the text refers to,
      "document":     {"id", "type", "type_name", "number", "title", "dates"}
    }

Every visible character of the source is in exactly one of: header, headings[].text,
chunks[].text, footnotes[].text (chunks[].footnotes are copies, for context).
"""

import re

from .structure import ARTICLE_START, Heading, Segment, article_start
from .text import fold, without_footnote_refs

FOOTNOTE_REF = re.compile(r"\[(\d+)\]")

# An article body that is nothing but one note in parentheses: "(Mülga: 2/7/2018-KHK-703/31 md.)"
ONLY_A_NOTE = re.compile(r"\s*[-–]?\s*\((?:[^()]|\([^()]*\))*\)\s*\.?\s*$")
STATUS_WORDS = {
    "repealed": re.compile(r"\bMULGA\b|YURURLUKTEN\s*KALDIRIL"),
    "annulled": re.compile(r"\bIPTAL"),                                 # by the Constitutional Court
    "merged": re.compile(r"ISLENMIS|ILGILI\s*OLUP|EKLENMISTIR"),        # "... ile ilgili olup yerine işlenmiştir"
}


def heading_text(heading):
    if heading.label and heading.name:
        return f"{heading.label}: {heading.name}"
    return heading.label or heading.name


def chunk_id(doc_id, segment, used):
    if segment.kind == "article":
        kind = segment.article_kind.lower().replace(" ", "-").replace("ç", "c").replace("ü", "u") \
            .replace("ğ", "g").replace("ı", "i").replace("ö", "o").replace("ş", "s")
        base = f"{kind}-{segment.number or 'x'}".replace("/", "")
    else:
        base = segment.kind
    candidate, n = base, 1
    while candidate in used:
        n += 1
        candidate = f"{base}~{n}"
    used.add(candidate)
    return f"{doc_id}/{candidate}"


def build_record(doc_id, document, info):
    """info: dict with type, type_name, number, title, dates, url (from the listing)."""
    footnotes = _footnotes(document.footnotes)
    context = {k: info[k] for k in ("id", "type", "type_name", "number", "title", "dates")}
    chunks, headings, used = [], [], set()

    for part in document.parts:
        if isinstance(part, Heading):
            headings.append({
                "text": part.text, "kind": part.kind, "label": part.label, "name": part.name,
                "level": part.level, "before_chunk": len(chunks),
            })
            continue
        text = "\n".join(block.text for block in part.blocks)
        refs = list(dict.fromkeys(FOOTNOTE_REF.findall(text)))
        chunks.append({
            "id": chunk_id(doc_id, part, used),
            "kind": part.kind,
            "article_kind": part.article_kind,
            "number": part.number,
            "title": part.title,
            "status": article_status(part) if part.kind == "article" else None,
            "path": [heading_text(h) for h in part.path],
            "text": text,
            "footnotes": [footnotes[r] for r in refs if r in footnotes],
            "document": context,
        })

    return {
        **info,
        "header": "\n".join(block.text for block in document.header),
        "headings": headings,
        "footnotes": list(footnotes.values()),
        "chunks": chunks,
    }


def article_status(segment):
    """What the text says became of an article whose text is gone.

    "repealed" (mülga), "annulled" (iptal, by the Constitutional Court), or "merged"
    (an article of an amending act, written into the law it amended). Only when the
    article's body is nothing but that note; the last action in the note counts
    ("(Değişik: ...; Mülga: ...)" is repealed). None means the text is here: it is
    not a judgement that the article is in force (it may have expired, or not yet
    taken effect).
    """
    start = next((i for i, b in enumerate(segment.blocks) if article_start(b)), len(segment.blocks) - 1)
    first = segment.blocks[start].text
    label = ARTICLE_START.match(fold(first))
    body = " ".join([first[label.end():] if label else first] + [b.text for b in segment.blocks[start + 1:]])
    body = without_footnote_refs(body)
    if not ONLY_A_NOTE.match(body):
        return None
    folded = fold(body)
    last = {status: max((m.start() for m in word.finditer(folded)), default=-1)
            for status, word in STATUS_WORDS.items()}
    status = max(last, key=last.get)
    return status if last[status] >= 0 else None


def _footnotes(blocks):
    """Footnote paragraphs grouped by footnote: {"6": {"id": "6", "text": "[6] ..."}}."""
    notes = {}
    for block in blocks:
        number = re.sub(r"\D", "", block.footnote)
        note = notes.setdefault(number, {"id": number, "text": ""})
        note["text"] = f"{note['text']}\n{block.text}" if note["text"] else block.text
    return notes
