"""rank_v2 (with and_v6) against the hand-written tests/vectors/rank_v2_vectors.json
(v3 phase, docs/plans/v3-synonyms.md section 5)."""

import json
from datetime import datetime
from pathlib import Path

import pytest

from archways_assistant.fakebackend import SYNONYMS_V4
from archways_assistant.feedindex import feed_row, search_feed
from archways_assistant.rank import points, question_terms, terms_for

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads(
    (ROOT / "tests" / "vectors" / "rank_v2_vectors.json").read_text("utf-8")
)
CONTRACT = json.loads(
    (ROOT / "contracts" / "search_announcements.schema.json").read_text("utf-8")
)
NOW = datetime.fromisoformat(DATA["now"])
ROWS = [feed_row(detail)[0] for detail in DATA["details"]]
BY_ID = {row["id"]: row for row in ROWS}
CASES = [(c, r) for c in DATA["cases"] for r in ("rank_v2", "rank_v1")]
IDS = [f"{c['name'][:2]}-{r}" for c, r in CASES]


@pytest.mark.parametrize(("case", "rank"), CASES, ids=IDS)
def test_question_terms(case, rank):
    terms = terms_for(rank, case["question"])
    expected = case[rank]["terms"]
    assert list(terms.words) == expected["words"]
    assert list(terms.ordinals) == expected["ordinals"]
    assert sorted(f"{m:02d}-{d:02d}" for m, d in terms.dates) == expected["dates"]
    assert sorted(str(n) for n in terms.numbers) == expected["numbers"]
    assert terms.possible == expected["possible"]


@pytest.mark.parametrize(("case", "rank"), CASES, ids=IDS)
def test_ranked_order_and_points(case, rank):
    found = search_feed(
        ROWS,
        case["arguments"],
        NOW,
        CONTRACT,
        question=case["question"],
        rank=rank,
        matcher="and_v6",
    )
    ids = [r["id"] for r in found]
    assert ids == case[rank]["expected_ids"]
    terms = terms_for(rank, case["question"])
    got = [
        points(terms, BY_ID[i]["title"].lower(), BY_ID[i]["body"].lower(), SYNONYMS_V4)
        for i in ids
    ]
    assert got == case[rank]["expected_points"]


def test_rank_v1_terms_are_unchanged():
    assert terms_for("rank_v1", "the 2nd sem") == question_terms("the 2nd sem")
    assert question_terms("the 2nd sem").ordinals == ()


def test_unknown_rank_is_refused():
    with pytest.raises(ValueError):
        terms_for("rank_v3", "q")
