"""Parser for mevzuat.gov.tr documents: article-level chunks with their context.

    from mevzuat_parser import parse_document
    record = parse_document("1.5.2709")
"""

from . import corpus
from .chunk import build_record
from .extract import extract_blocks
from .patches import apply_patches
from .structure import parse_structure


def document_info(doc_id):
    listing = corpus.listing(doc_id)
    meta = corpus.download_meta(doc_id)
    doc_type = corpus.doc_type(doc_id)
    return {
        "id": doc_id,
        "type": doc_type,
        "type_name": "Anayasa" if doc_id == corpus.CONSTITUTION_ID else corpus.TYPE_NAMES.get(doc_type, ""),
        "number": listing.get("no") or doc_id.split(".")[-1],
        "title": listing.get("title") or meta.get("title", ""),
        "dates": {
            "resmi_gazete": listing.get("rg_date"),
            "resmi_gazete_sayi": listing.get("rg_no"),
            "kabul": listing.get("kabul"),
        },
        "url": meta.get("url", ""),
    }


def parse_html(doc_id, raw_bytes, info=None):
    info = info or document_info(doc_id)
    blocks = apply_patches(doc_id, extract_blocks(raw_bytes))
    document = parse_structure(blocks, listing_title=info["title"])
    return build_record(doc_id, document, info)


def parse_document(doc_id):
    return parse_html(doc_id, corpus.source_path(doc_id).read_bytes())
