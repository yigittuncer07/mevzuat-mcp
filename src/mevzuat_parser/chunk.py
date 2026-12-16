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
      "path":         ["İKİNCİ KISIM: Temel Haklar ve Ödevler", ...],
      "text":         the verbatim lines of the chunk, joined with newlines,
      "footnotes":    copies of the footnotes the text refers to,
      "document":     {"id", "type", "type_name", "number", "title", "dates"}
    }

Every visible character of the source is in exactly one of: header, headings[].text,
chunks[].text, footnotes[].text (chunks[].footnotes are copies, for context).
"""

import re

from .structure import Heading, Segment

FOOTNOTE_REF = re.compile(r"\[(\d+)\]")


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


def _footnotes(blocks):
    """Footnote paragraphs grouped by footnote: {"6": {"id": "6", "text": "[6] ..."}}."""
    notes = {}
    for block in blocks:
        number = re.sub(r"\D", "", block.footnote)
        note = notes.setdefault(number, {"id": number, "text": ""})
        note["text"] = f"{note['text']}\n{block.text}" if note["text"] else block.text
    return notes
