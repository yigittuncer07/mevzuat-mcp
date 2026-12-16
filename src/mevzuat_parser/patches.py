"""Fixes for single documents that break a shared rule.

A patch never changes text (the output must stay lossless). It only changes how
blocks are cut or read, for one document, before the structure stage runs.

To add one: find the document's blocks with `python tools/blocks.py ID`, write a
function that takes and returns the list of blocks, and register it in PATCHES
with a comment saying what is wrong with the source. The helpers below cover the
usual cases.
"""

from dataclasses import replace

from .extract import Block

PATCHES = {}


def patch(*doc_ids):
    """Decorator: register a function as the patch for the given documents."""
    def register(function):
        for doc_id in doc_ids:
            PATCHES.setdefault(doc_id, []).append(function)
        return function
    return register


def apply_patches(doc_id, blocks):
    for function in PATCHES.get(doc_id, []):
        blocks = function(blocks)
    return blocks


# --- helpers ---------------------------------------------------------------

def find(blocks, starts_with):
    """Index of the only block starting with the given text (fails loudly otherwise)."""
    hits = [i for i, b in enumerate(blocks) if b.text.startswith(starts_with)]
    if len(hits) != 1:
        raise ValueError(f"patch expected one block starting with {starts_with!r}, found {len(hits)}")
    return hits[0]


def split_block(blocks, index, before):
    """Split blocks[index] in two, the second part starting at the text `before`."""
    block = blocks[index]
    at = block.text.index(before)
    first, second = block.text[:at].rstrip(), block.text[at:]
    return blocks[:index] + [Block(first, block.kind, block.bold, block.center, block.footnote, block.table),
                             Block(second, block.kind, False, block.center, block.footnote, block.table)
                             ] + blocks[index + 1:]


def mark_article(blocks, starts_with, article_kind, number):
    """Make the block starting with the given text an article start the rules missed."""
    index = find(blocks, starts_with)
    return blocks[:index] + [replace(blocks[index], article=(article_kind, number))] + blocks[index + 1:]


# --- patches ---------------------------------------------------------------

@patch("7.5.5489")
def dash_before_number(blocks):
    # "Madde -56 a) Müfettişler ...": the dash is typed before the number.
    return mark_article(blocks, "Madde -56 a)", "Madde", "56")


@patch("1.5.6322")
def range_with_dash_before_ila(blocks):
    # "MADDE 4 – ilâ 13 – (...)": a range of articles written with a dash before "ilâ".
    return mark_article(blocks, "MADDE 4 – ilâ 13 –", "Madde", "4-13")
