"""Golden snapshots: the parsed structure of chosen documents must not change.

Each file in tests/golden/ is the snapshot of one document (see checks.snapshot).
When a change to the rules is meant to change one, check the new output and
refresh it with `python tools/golden.py ID`; `git diff tests/golden` shows the
difference.
"""

import json
from collections import Counter
from pathlib import Path

import pytest

from mevzuat_parser import corpus, parse_document
from mevzuat_parser.checks import lossless, snapshot

GOLDEN_DIR = Path(__file__).parent / "golden"
GOLDEN_IDS = sorted(f.stem for f in GOLDEN_DIR.glob("*.json"))


@pytest.mark.parametrize("doc_id", GOLDEN_IDS)
def test_snapshot(doc_id):
    expected = json.loads((GOLDEN_DIR / f"{doc_id}.json").read_text())
    record = parse_document(doc_id)
    assert lossless(record, corpus.source_path(doc_id).read_bytes()) is None
    assert snapshot(record) == expected


def test_every_priority_type_has_five_snapshots():
    per_type = Counter(corpus.doc_type(doc_id) for doc_id in GOLDEN_IDS)
    for doc_type in corpus.PRIORITY_TYPES:
        assert per_type[doc_type] >= 5, f"type {doc_type}: {per_type[doc_type]} snapshots"
    assert corpus.CONSTITUTION_ID in GOLDEN_IDS
