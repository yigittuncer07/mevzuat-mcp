"""Finding source documents and their listing metadata in the crawler's output folder.

Layout written by pull.py:
    mevzuat_data/docs/<type>/<id>.html        the page
    mevzuat_data/docs/<type>/<id>.meta.json   download details (url, title, variant)
    mevzuat_data/inventory/*.jsonl            listing rows (title, dates, numbers)
"""

import json
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "mevzuat_data"

TYPE_NAMES = {
    1: "Kanun",
    19: "Cumhurbaşkanlığı Kararnamesi",
    4: "Kanun Hükmünde Kararname",
    21: "Cumhurbaşkanlığı Yönetmeliği",
    3: "Bakanlar Kurulu Yönetmeliği",
    7: "Kurum ve Kuruluş Yönetmeliği",
    8: "Üniversite Yönetmeliği",
}
PRIORITY_TYPES = list(TYPE_NAMES)
CONSTITUTION_ID = "1.5.2709"


def doc_type(doc_id):
    return int(doc_id.split(".")[0])


def source_path(doc_id, data_dir=DATA_DIR):
    return Path(data_dir) / "docs" / str(doc_type(doc_id)) / f"{doc_id}.html"


def list_documents(types=PRIORITY_TYPES, data_dir=DATA_DIR):
    """Ids of every HTML source file of the given types, sorted."""
    ids = []
    for t in types:
        ids += [p.name[:-len(".html")] for p in (Path(data_dir) / "docs" / str(t)).glob("*.html")]
    return sorted(ids, key=lambda i: [int(part) for part in i.split(".")])


@lru_cache(maxsize=1)
def _inventory(data_dir):
    rows = {}
    for path in sorted((Path(data_dir) / "inventory").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                rows[row["id"]] = row
    return rows


def listing(doc_id, data_dir=DATA_DIR):
    """The site's listing row for a document: title, numbers, dates (may be {})."""
    return _inventory(str(data_dir)).get(doc_id, {})


def download_meta(doc_id, data_dir=DATA_DIR):
    path = source_path(doc_id, data_dir).parent / f"{doc_id}.meta.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
