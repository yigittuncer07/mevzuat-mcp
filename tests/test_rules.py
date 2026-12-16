"""The shared rules on lines taken from the corpus, including the tricky ones."""

import pytest

from mevzuat_parser.chunk import article_status
from mevzuat_parser.extract import Block
from mevzuat_parser.structure import Segment, article_start, heading_label, parse_structure
from mevzuat_parser.text import fold


@pytest.mark.parametrize("text, expected", [
    ("MADDE 1 – (1) Bu Yönetmeliğin amacı", ("Madde", "1")),
    ("Madde 5- Hukuk mahkemeleri", ("Madde", "5")),
    ("MADDE 35/A- (Ek:7/11/2024-7531/13 md.)", ("Madde", "35/A")),
    ("Madde 308/Ç – Hakkında", ("Madde", "308/Ç")),          # Turkish letter kept
    ("Madde 48A – (Ek:RG-1/1/2020)", ("Madde", "48A")),
    ("Geçici Madde 1 – Bu maddenin", ("Geçici Madde", "1")),
    ("EK GEÇİCİ MADDE 3- (Ek:", ("Ek Geçici Madde", "3")),
    ("Ek Madde 2 – (Ek: 3/4/2003)", ("Ek Madde", "2")),
    ("Mükerrer Madde 12 – Vergi", ("Mükerrer Madde", "12")),
    ("MADDE 428 İşyerinin kapatılması", ("Madde", "428")),   # no dash: new sentence after the number
    ("Madde l5 – Yanlış okunmuş", ("Madde", "15")),         # OCR: l for 1
    ("Madde 56-62 – (Mülga:", ("Madde", "56-62")),           # range of repealed articles
    ("Madde 2-a) Kurum", ("Madde", "2")),
    ("GEÇİCİ MADDE- 2925 sayılı Kanun", ("Geçici Madde", "")),
    ("MADE 36 – (1) Acentelikler", ("Madde", "36")),          # typo in the source
])
def test_article_start(text, expected):
    assert article_start(Block(text)) == expected


@pytest.mark.parametrize("text", [
    "Madde 13'de belirtilen",
    "Madde 5 hükmü saklıdır.",
    "Madde 21-b ila d bentleri",
    "Madde 10-c6.1'deki",
    "Bu maddenin uygulanmasında",
])
def test_not_article_start(text):
    assert article_start(Block(text)) is None


def test_table_row_is_never_an_article_start():
    assert article_start(Block("Madde 1 – | Amaç", kind="row")) is None


@pytest.mark.parametrize("text, level, label", [
    ("BİRİNCİ KISIM", 2, "BİRİNCİ KISIM"),
    ("İKİNCİ BÖLÜM", 4, "İKİNCİ BÖLÜM"),
    ("I. BÖLÜM", 4, "I. BÖLÜM"),
    ("BÖLÜM - 1", 4, "BÖLÜM - 1"),
    ("BİRİNCİ FASIL", 5, "BİRİNCİ FASIL"),
])
def test_heading_label(text, level, label):
    assert heading_label(Block(text, bold=True, center=True))[:2] == (level, label)


def test_body_sentence_is_not_a_heading():
    assert heading_label(Block("Birinci bölümde sayılan işler şunlardır.")) is None


def test_fold_keeps_length():
    text = "Geçici Madde 308/Ç: ŞİRKETİN ığdır"
    assert len(fold(text)) == len(text)
    assert fold("Geçici Madde") == "GECICI MADDE"


def test_small_document_structure():
    blocks = [
        Block("ÖRNEK YÖNETMELİK", bold=True, center=True),
        Block("BİRİNCİ BÖLÜM", bold=True, center=True),
        Block("Amaç ve Kapsam", bold=True, center=True),
        Block("Amaç", bold=True),
        Block("MADDE 1 – (1) Bu Yönetmeliğin amacı örnektir."),
        Block("(2) İkinci fıkra."),
        Block("Geçici hükümler", bold=True, center=True),
        Block("GEÇİCİ MADDE 1 – (1) Geçiş hükmü."),
        Block("EK-1", bold=True, center=True),
        Block("Liste içeriği"),
    ]
    document = parse_structure(blocks, "Örnek Yönetmelik")
    assert [b.text for b in document.header] == ["ÖRNEK YÖNETMELİK"]
    kinds = [(s.kind, s.article_kind, s.number) for s in document.segments]
    assert kinds == [("article", "Madde", "1"), ("article", "Geçici Madde", "1"), ("annex", "", "")]
    first = document.segments[0]
    assert first.title == "Amaç"
    assert [h.text for h in first.path] == ["BİRİNCİ BÖLÜM Amaç ve Kapsam"]


def test_outline_marked_line_is_an_article_title():
    # The Constitution titles its articles "3. Görev ve yetkileri".
    blocks = [Block("ANAYASA", bold=True, center=True),
              Block("Madde 147 – Üyeler oniki yıl için seçilirler."),
              Block("3. Görev ve yetkileri"),
              Block("Madde 148 – Anayasa Mahkemesi, kanunları denetler.")]
    titles = [s.title for s in parse_structure(blocks, "Anayasa").segments]
    assert titles == ["", "3. Görev ve yetkileri"]


def test_sentence_before_an_article_is_not_its_title():
    blocks = [Block("ÖRNEK KANUN", bold=True, center=True),
              Block("Madde 22 – 1. Bağlı ortaklıklar kurulur."),
              Block("2. Mevcut müesseselerin bağlı ortaklık haline getirilmesi Cumhurbaşkanınca yapılır.8"),
              Block("Madde 23 – Metin.")]
    document = parse_structure(blocks, "Örnek Kanun")
    assert [s.title for s in document.segments] == ["", ""]
    assert not document.segments[1].path


def test_plain_articles_under_a_temporary_heading():
    blocks = [Block("ÖRNEK YÖNETMELİK", bold=True, center=True),
              Block("MADDE 1 – Metin."),
              Block("MADDE 2 – Metin."),
              Block("GEÇİCİ MADDELER", bold=True, center=True),
              Block("MADDE 1 – Geçiş hükmü."),           # numbering restarts: a temporary article
              Block("Yürürlük"),
              Block("MADDE 3 – Bu Yönetmelik yayımı tarihinde yürürlüğe girer.")]   # continues: regular
    kinds = [(s.article_kind, s.number) for s in parse_structure(blocks, "Örnek Yönetmelik").segments]
    assert kinds == [("Madde", "1"), ("Madde", "2"), ("Geçici Madde", "1"), ("Madde", "3")]


@pytest.mark.parametrize("lines, status", [
    (["Madde 9 – (Mülga: 11/10/2011-KHK-663/58 md.)"], "repealed"),
    (["Amaç", "MADDE 1- (Mülga: 2/7/2018-KHK-703/31 md.)[4]"], "repealed"),
    (["Madde 43 – (Değişik: 5/1/1988 - KHK - 308/4 md.; İptal: Anayasa Mahkemesinin 22/12/1988 "
      "tarih ve E. 1988/5, K. 1988/55 sayılı Kararı ile.)"], "annulled"),
    (["MADDE 9 ilâ 15 – (16/5/2006 tarihli ve 5502 sayılı Kanun ile ilgili olup yerine işlenmiştir.)"], "merged"),
    (["Madde 56-62 – (Mülga: 1/1/2000-4000/1 md.)"], "repealed"),
    # The text is there: no status.
    (["Madde 5 – (Değişik: 1/1/2000-4000/1 md.)", "Bu Kanunun amacı ..."], None),
    (["Madde 12 – (1) (Mülga ikinci fıkra: 1/1/2000) Birinci fıkra metni."], None),
    (["Madde 3 – (Ek: 1/1/2000-4000/1 md.)"], None),
])
def test_article_status(lines, status):
    blocks = [Block(line) for line in lines]
    assert article_status(Segment("article", blocks=blocks)) == status
