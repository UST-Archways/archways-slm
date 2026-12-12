"""and_v6 (with rank_v1) against the hand-written tests/vectors/and_v6_vectors.json,
and the frozen synonyms v4 file (v3 phase, docs/plans/v3-synonyms.md)."""

import hashlib
import json
from datetime import datetime
from pathlib import Path

import pytest

from archways_assistant.fakebackend import (
    AND_V3_RULES,
    SYNONYMS_V3,
    SYNONYMS_V4,
    WHOLE_WORD_V4,
    plural_groups,
)
from archways_assistant.feedindex import feed_row, search_feed
from archways_assistant.rank import points, question_terms

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads(
    (ROOT / "tests" / "vectors" / "and_v6_vectors.json").read_text("utf-8")
)
CONTRACT = json.loads(
    (ROOT / "contracts" / "search_announcements.schema.json").read_text("utf-8")
)
V4 = ROOT / "contracts" / "search_synonyms_v4.json"
NOW = datetime.fromisoformat(DATA["now"])
ROWS = [feed_row(detail)[0] for detail in DATA["details"]]
BY_ID = {row["id"]: row for row in ROWS}
CASES = [(c, m) for c in DATA["cases"] for m in ("and_v6", "and_v5")]
COLLISIONS = (
    "seminar",
    "disseminated",
    "accreditation",
    "deadline",
    "monitor",
    "including",
    "unauthorized",
    "professors",
)


def test_the_frozen_map():
    assert hashlib.sha256(V4.read_bytes()).hexdigest() == DATA["synonyms_sha256"]
    assert AND_V3_RULES["and_v6"] is SYNONYMS_V4
    # v4 = v3 + 48 new terms; v3 entries unchanged except semestre's merge.
    changed = {k for k in SYNONYMS_V3 if SYNONYMS_V4[k] != SYNONYMS_V3[k]}
    assert changed == {"semestre"}
    assert (
        SYNONYMS_V4["semestre"][: len(SYNONYMS_V3["semestre"])]
        == (SYNONYMS_V3["semestre"])
    )
    assert len(SYNONYMS_V4) - len(SYNONYMS_V3) == 48
    assert len(WHOLE_WORD_V4) == 20
    assert not WHOLE_WORD_V4 & SYNONYMS_V3.keys()


def test_one_vector_per_step_1_collision():
    assert sorted(c["collision"] for c in DATA["cases"] if "collision" in c) == sorted(
        COLLISIONS
    )


def test_a_whole_word_key_moves_to_the_whole_word_list():
    assert plural_groups("sem", SYNONYMS_V4) == [
        (["first term", "second term", "special term"], ["sem"])
    ]
    assert plural_groups("sem", SYNONYMS_V3) == [(["sem"], [])]


@pytest.mark.parametrize(
    ("case", "matcher"), CASES, ids=[f"{c['name'][:3]}-{m}" for c, m in CASES]
)
def test_and_v6_vectors(case, matcher):
    found = search_feed(
        ROWS,
        case["arguments"],
        NOW,
        CONTRACT,
        question=case["question"],
        rank="rank_v1",
        matcher=matcher,
    )
    expected = case[matcher]
    ids = [r["id"] for r in found]
    assert ids == expected["expected_ids"]
    terms = question_terms(case["question"])
    got_points = [
        points(
            terms,
            BY_ID[i]["title"].lower(),
            BY_ID[i]["body"].lower(),
            AND_V3_RULES[matcher],
        )
        for i in ids
    ]
    assert got_points == expected["expected_points"]
