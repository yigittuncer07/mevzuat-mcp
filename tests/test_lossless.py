"""The lossless check must catch dropped, duplicated and reordered text."""

import copy

import pytest

from mevzuat_parser import corpus, parse_document
from mevzuat_parser.checks import lossless

DOC_ID = "1.5.5235"     # a law with headings, articles and footnotes


@pytest.fixture(scope="module")
def parsed():
    return parse_document(DOC_ID), corpus.source_path(DOC_ID).read_bytes()


def test_parsed_document_is_lossless(parsed):
    record, raw = parsed
    assert lossless(record, raw) is None


def test_whitespace_and_cell_separators_do_not_count(parsed):
    record, raw = copy.deepcopy(parsed[0]), parsed[1]
    record["chunks"][3]["text"] = record["chunks"][3]["text"].replace(" ", "  \n | ")
    assert lossless(record, raw) is None


def test_dropped_word(parsed):
    record, raw = copy.deepcopy(parsed[0]), parsed[1]
    chunk = record["chunks"][5]
    chunk["text"] = chunk["text"].replace("mahkemeleri", "", 1)
    assert lossless(record, raw) is not None


def test_dropped_chunk(parsed):
    record, raw = copy.deepcopy(parsed[0]), parsed[1]
    del record["chunks"][7]
    assert lossless(record, raw) is not None


def test_dropped_heading(parsed):
    record, raw = copy.deepcopy(parsed[0]), parsed[1]
    del record["headings"][1]
    assert lossless(record, raw) is not None


def test_dropped_footnote(parsed):
    record, raw = copy.deepcopy(parsed[0]), parsed[1]
    assert record["footnotes"]
    del record["footnotes"][-1]
    assert lossless(record, raw) is not None


def test_duplicated_chunk(parsed):
    record, raw = copy.deepcopy(parsed[0]), parsed[1]
    record["chunks"].insert(4, copy.deepcopy(record["chunks"][4]))
    assert lossless(record, raw) is not None


def test_reordered_chunks(parsed):
    record, raw = copy.deepcopy(parsed[0]), parsed[1]
    chunks = record["chunks"]
    chunks[2], chunks[3] = chunks[3], chunks[2]
    assert lossless(record, raw) is not None


def test_heading_moved(parsed):
    record, raw = copy.deepcopy(parsed[0]), parsed[1]
    record["headings"][2]["before_chunk"] += 1
    assert lossless(record, raw) is not None


def test_text_the_html_parser_loses_is_caught():
    # The reference text does not come from lxml: here the page claims a <dıv> tag
    # (Turkish case conversion), which libxml2 would stop at.
    raw = "<html><body><p>Başlık</p><dıv>MADDE 1 – Metin.</dıv></body></html>".encode()
    record = {"header": "Başlık", "headings": [], "chunks": [], "footnotes": []}
    assert lossless(record, raw) is not None
