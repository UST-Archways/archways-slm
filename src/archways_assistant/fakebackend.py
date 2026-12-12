"""Fake search_announcements backend: the rules the Spring app will apply.

The end-to-end probe runs searches through this instead of a database.
tests/vectors/search_vectors.json pins the expected ids for given rows and
arguments, so the Spring side can run the same vectors against its query.

Rules, in order:
1. Arguments are validated against the contract; invalid ones raise
   InvalidArguments, as Spring rejects them. Missing days and limit take the
   contract defaults.
2. A row is visible only if its status is PUBLISHED, it is not archived, and
   its published_at is not after now. It must also be within the last
   `days` days: now - days <= published_at <= now.
3. Matching depends on the matcher (default DEFAULT_MATCHER):
   - and_v1: the query is lowercased and split on whitespace, and STOPWORDS
     are dropped. Every remaining word must appear in the title or in the
     body as a plain substring (AND across words), like
     ILIKE '%word%' ESCAPE '\\' per word.
   - and_v2 (search contract v2): and_v1 plus the frozen map in
     contracts/search_synonyms_v1.json. The map's extra_stopwords
     ("kapag") are dropped too (AND_V2_STOPWORDS; and_v1 and prefix_v2
     keep STOPWORDS). Each remaining word becomes a group: the word, then
     its synonyms (SYNONYMS; keys are whole lowercased query words). A
     group matches if any member is a plain substring of the title or body
     (OR within a group); every group must match (AND across groups).
     The map was built from dev-set retrieval failures and is never tuned
     afterwards: a change is a new map file and a new matcher. Spring must
     load the same file and pass tests/vectors/search_vectors_and_v2.json.
     Untested on real announcements: "due" also matches "due to".
   - and_v3 (search contract v3; rule fixed 2026-11-07 before any run):
     and_v2 plus a plural alternative. Same stopwords, same synonym file;
     the word and its synonyms keep and_v2's plain substring matching.
     A query word (lowercased, whitespace-split, after stopwords) is
     eligible if it has 5 or more characters (code points), ends in "s",
     and does not end in "ss", "us" or "is". Its plural alternative is the
     word without that trailing "s", and it is added only if it starts and
     ends with a word character. The alternative matches only as a WHOLE
     WORD: an occurrence in the lowercased title or body with no word
     character immediately before it or after it. A word character is "_",
     a Unicode letter (category L*) or a decimal digit (category Nd). The
     group matches if the word or a synonym is a substring, or the
     alternative occurs as a whole word (OR within the group); AND across
     groups as before. Spring: (title ILIKE ? OR body ILIKE ? ... OR
     title ~* ? OR body ~* ?) with the pattern '\\m' + stem + '\\M', every
     ASCII punctuation character of the stem escaped with a backslash
     (word_regex()); it must pass tests/vectors/search_vectors_and_v3.json.
     Postgres decides word characters by its locale (alnum or "_"); for
     non-ASCII letters and digits that may differ from the rule here
     (documented gap, untested). Examples: "forms" adds "form", which
     matches "drop form." but not "information", "uniform", "platform" or
     "form_id"; "uniforms" adds "uniform"; "exams" adds "exam", which does
     not match "example".
   - and_v4, and_v5, and_v6: and_v3's rules with synonyms v2, v3 and v4.
     and_v6 (docs/plans/v3-synonyms.md section 4) adds one rule: a query
     word in v4's whole_word_keys ("sem", "cr", "2nd", ...) matches only as
     a whole word, like the plural alternative; its expansions stay
     substrings (tests/vectors/and_v6_vectors.json).
   - prefix_v2: query, title and body are lowercased and split into words
     (runs of letters and digits; anything else separates words), and
     STOPWORDS are dropped from the query. Each query word of 5 or more
     characters becomes its first 4 characters (its stem); shorter words
     stay whole. A row matches if at least ceil(n/2) of the n stems each
     start some word of the title or body. A stem that starts a title word
     scores 2, otherwise one that starts a body word scores 1.
   No query words left means no results.
4. Highest score first (and_v1, and_v2 and and_v3 score every match 0), then newest
   published_at, then id ascending; then limit.
5. Each row is returned in the contract's announcement shape: published_at
   gets STORED_ZONE and becomes posted_at, and the body is cut to
   EXCERPT_CHARS characters and becomes excerpt.

Seed rows store published_at as a naive timestamp, like the database column.
Python's str.lower() stands in for Postgres case folding; they can differ
for some non-ASCII letters.

Pure apart from reading the frozen synonym map once at import: no other
I/O and no clock; `now` is always passed in.
"""

import json
import math
import re
import string
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

# UNVERIFIED: the zone the database stores published_at in. Confirm the
# stored zone with the team before relying on it.
STORED_ZONE = timezone(timedelta(hours=8), "Asia/Manila")
EXCERPT_CHARS = 500
PUBLISHED = "PUBLISHED"
# Small on purpose. Spring must use the same list
# (tests/vectors/search_vectors.json carries a copy).
STOPWORDS = frozenset(
    {
        # English
        "a",
        "about",
        "an",
        "and",
        "any",
        "are",
        "at",
        "for",
        "from",
        "how",
        "in",
        "is",
        "of",
        "on",
        "or",
        "the",
        "there",
        "to",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
        # Filipino
        "ang",
        "ano",
        "ba",
        "kailan",
        "mga",
        "ng",
        "po",
        "sa",
        "yung",
        # Every row is an announcement, so these words never narrow a search.
        "announcement",
        "announcements",
    }
)


SYNONYMS_PATH = (
    Path(__file__).resolve().parents[2] / "contracts" / "search_synonyms_v1.json"
)
_SYNONYM_MAP = json.loads(SYNONYMS_PATH.read_text(encoding="utf-8"))
SYNONYMS: dict[str, list[str]] = _SYNONYM_MAP["synonyms"]
AND_V2_STOPWORDS = STOPWORDS | frozenset(_SYNONYM_MAP["extra_stopwords"])
# and_v4 (accuracy-phase.md section 3 (c)): and_v3's rules with synonyms v2
# (v1 plus "pasok" -> "class"); the same extra stopwords.
_SYNONYM_MAP_V2 = json.loads(
    (SYNONYMS_PATH.parent / "search_synonyms_v2.json").read_text(encoding="utf-8")
)
SYNONYMS_V2: dict[str, list[str]] = _SYNONYM_MAP_V2["synonyms"]
if frozenset(_SYNONYM_MAP_V2["extra_stopwords"]) != frozenset(
    _SYNONYM_MAP["extra_stopwords"]
):
    raise RuntimeError("synonyms v2 must keep v1's extra stopwords")
# and_v5 (v2 fix (e), docs/plans/v2-improvements.md): and_v3's rules with
# synonyms v3 (v2 plus the Taglish lexicon v1); the same extra stopwords.
_SYNONYM_MAP_V3 = json.loads(
    (SYNONYMS_PATH.parent / "search_synonyms_v3.json").read_text(encoding="utf-8")
)
SYNONYMS_V3: dict[str, list[str]] = _SYNONYM_MAP_V3["synonyms"]
if frozenset(_SYNONYM_MAP_V3["extra_stopwords"]) != frozenset(
    _SYNONYM_MAP["extra_stopwords"]
):
    raise RuntimeError("synonyms v3 must keep v1's extra stopwords")
# and_v6 (v3 phase, docs/plans/v3-synonyms.md section 4): and_v3's rules with
# synonyms v4 (v3 plus the v4 terms), and one rule: a query word in the map's
# whole_word_keys matches only as a WHOLE WORD (never as a substring); its
# expansions still match as substrings. The same extra stopwords.
_SYNONYM_MAP_V4 = json.loads(
    (SYNONYMS_PATH.parent / "search_synonyms_v4.json").read_text(encoding="utf-8")
)
SYNONYMS_V4: dict[str, list[str]] = _SYNONYM_MAP_V4["synonyms"]
WHOLE_WORD_V4 = frozenset(_SYNONYM_MAP_V4["whole_word_keys"])
if frozenset(_SYNONYM_MAP_V4["extra_stopwords"]) != frozenset(
    _SYNONYM_MAP["extra_stopwords"]
):
    raise RuntimeError("synonyms v4 must keep v1's extra stopwords")
if not WHOLE_WORD_V4 <= SYNONYMS_V4.keys():
    raise RuntimeError("every whole-word key must be a key of synonyms v4")
MATCHERS = ("and_v1", "prefix_v2", "and_v2", "and_v3", "and_v4", "and_v5", "and_v6")
# The matchers that use and_v3's rules, with their synonym maps.
AND_V3_RULES = {
    "and_v3": SYNONYMS,
    "and_v4": SYNONYMS_V2,
    "and_v5": SYNONYMS_V3,
    "and_v6": SYNONYMS_V4,
}
# and_v2 replaced and_v1 on 2026-10-31, and and_v3 replaced and_v2 on
# 2026-11-07 (devlog); the older matchers stay for comparisons.
DEFAULT_MATCHER = "and_v3"
# prefix_v2: words this long or longer are cut to their first STEM_CHARS.
STEM_MIN_CHARS = 5
STEM_CHARS = 4
WORD = re.compile(r"[^\W_]+")


class InvalidArguments(ValueError):
    pass


def ilike_pattern(word: str) -> str:
    """The ILIKE pattern Spring should bind for one query word (escape char \\)."""
    escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def query_words(query: str) -> list[str]:
    return [word for word in query.lower().split() if word not in STOPWORDS]


def is_word_char(ch: str) -> bool:
    """and_v3 word character: "_", a Unicode letter (L*) or a decimal digit (Nd)."""
    category = unicodedata.category(ch)
    return ch == "_" or category.startswith("L") or category == "Nd"


def plural_alternative(word: str) -> str | None:
    """and_v3: the word without its trailing "s" if eligible, else None."""
    if len(word) < 5 or not word.endswith("s") or word.endswith(("ss", "us", "is")):
        return None
    stem = word[:-1]
    if not (is_word_char(stem[0]) and is_word_char(stem[-1])):
        return None
    return stem


def whole_word_in(stem: str, text: str) -> bool:
    """Whether stem occurs in text with no word character just before or after."""
    start = text.find(stem)
    while start != -1:
        end = start + len(stem)
        before = start == 0 or not is_word_char(text[start - 1])
        after = end == len(text) or not is_word_char(text[end])
        if before and after:
            return True
        start = text.find(stem, start + 1)
    return False


def word_regex(stem: str) -> str:
    """The Postgres ARE Spring binds for ~* (and_v3 plural alternative)."""
    escaped = "".join("\\" + ch if ch in string.punctuation else ch for ch in stem)
    return r"\m" + escaped + r"\M"


def whole_word_keys(synonyms: dict[str, list[str]]) -> frozenset[str]:
    """The keys of this synonym map that match only as whole words (and_v6).

    Tied to the map itself, so every user of the v4 map (the matcher, rank's
    one-word test, the excerpt window) applies the same rule.
    """
    return WHOLE_WORD_V4 if synonyms is SYNONYMS_V4 else frozenset()


def plural_groups(
    query: str, synonyms: dict[str, list[str]] = SYNONYMS
) -> list[tuple[list[str], list[str]]]:
    """and_v3 groups: (substring alternatives, whole-word alternatives).

    The substring alternatives are the word and its synonyms; the whole-word
    ones are its plural alternative, if any. A whole_word key (and_v6) moves
    from the first list to the front of the second.
    """
    whole = whole_word_keys(synonyms)
    out = []
    for group in synonym_groups(query, synonyms):
        stems = [] if (stem := plural_alternative(group[0])) is None else [stem]
        if group[0] in whole:
            out.append((group[1:], [group[0], *stems]))
        else:
            out.append((group, stems))
    return out


def synonym_groups(
    query: str, synonyms: dict[str, list[str]] = SYNONYMS
) -> list[list[str]]:
    """and_v2 groups, in query order: each word, then its synonyms."""
    words = [word for word in query.lower().split() if word not in AND_V2_STOPWORDS]
    return [[word, *synonyms.get(word, [])] for word in words]


def prefix_stems(query: str) -> list[str]:
    """prefix_v2 query stems, in query order."""
    words = [word for word in WORD.findall(query.lower()) if word not in STOPWORDS]
    return [
        word[:STEM_CHARS] if len(word) >= STEM_MIN_CHARS else word for word in words
    ]


def prefix_score(stems: list[str], title: str, body: str) -> int | None:
    """prefix_v2 score of a row, or None if too few stems match."""
    title_words = WORD.findall(title.lower())
    body_words = WORD.findall(body.lower())
    matched = score = 0
    for stem in stems:
        if any(word.startswith(stem) for word in title_words):
            matched += 1
            score += 2
        elif any(word.startswith(stem) for word in body_words):
            matched += 1
            score += 1
    return score if matched >= math.ceil(len(stems) / 2) else None


def published_at(row: dict) -> datetime:
    """The row's naive published_at with STORED_ZONE attached."""
    value = datetime.fromisoformat(row["published_at"])
    if value.tzinfo is not None:
        raise ValueError(f"{row['id']}: published_at must be naive (no zone)")
    return value.replace(tzinfo=STORED_ZONE)


def is_visible(row: dict, now: datetime) -> bool:
    """Whether the row may ever reach the model at now, ignoring the days window."""
    return (
        row["status"] == PUBLISHED
        and not row["is_archived"]
        and published_at(row) <= now
    )


def to_announcement(row: dict) -> dict:
    return {
        "id": row["id"],
        "title": row["title"],
        "excerpt": row["body"][:EXCERPT_CHARS],
        "office": row["office"],
        "priority": row["priority"],
        "year_level": row["year_level"],
        "posted_at": published_at(row).isoformat(),
    }


def search_announcements(
    rows: list[dict],
    arguments: dict,
    now: datetime,
    contract: dict,
    matcher: str = DEFAULT_MATCHER,
    *,
    question: str | None = None,
    rank: str | None = None,
    excerpt: str | None = None,
    window_days: int | None = None,
) -> list[dict]:
    """Run one search over seed rows at now. See the module docstring for the rules.

    rank "rank_v1" (and_v3 only) orders the matched rows by overlap with the
    raw question before the cut (rank.py); None keeps newest first.
    window_days replaces the validated days for the window only (window_v1's
    fallback, feedindex.search_feed_window); it never comes from the model.
    """
    if now.tzinfo is None:
        raise ValueError("now must have a time zone")
    if matcher not in MATCHERS:
        raise ValueError(f"unknown matcher {matcher!r}")
    if rank is not None:
        from archways_assistant import rank as ranking  # rank imports this module

        if rank not in ranking.RANKS or matcher not in AND_V3_RULES or question is None:
            raise ValueError("rank needs an and_v3-rules matcher, and the question")
        terms = ranking.terms_for(rank, question)
    schema = contract["$defs"]["arguments"]
    errors = [
        error.message for error in Draft202012Validator(schema).iter_errors(arguments)
    ]
    if errors:
        raise InvalidArguments("; ".join(sorted(errors)))
    properties = schema["properties"]
    days = arguments.get("days", properties["days"]["default"])
    limit = arguments.get("limit", properties["limit"]["default"])
    if matcher == "and_v1":
        words = query_words(arguments["query"])
    elif matcher == "and_v2":
        words = synonym_groups(arguments["query"])
    elif matcher in AND_V3_RULES:
        words = plural_groups(arguments["query"], AND_V3_RULES[matcher])
    else:
        words = prefix_stems(arguments["query"])
    if not words:
        return []

    since = now - timedelta(days=days if window_days is None else window_days)
    matches = []  # (score, row)
    for row in rows:
        if not is_visible(row, now) or published_at(row) < since:
            continue
        if matcher == "and_v1":
            title, body = row["title"].lower(), row["body"].lower()
            if all(word in title or word in body for word in words):
                matches.append((0, row))
        elif matcher == "and_v2":
            title, body = row["title"].lower(), row["body"].lower()
            if all(
                any(alt in title or alt in body for alt in group) for group in words
            ):
                matches.append((0, row))
        elif matcher in AND_V3_RULES:
            title, body = row["title"].lower(), row["body"].lower()
            if all(
                any(alt in title or alt in body for alt in subs)
                or any(whole_word_in(s, title) or whole_word_in(s, body) for s in stems)
                for subs, stems in words
            ):
                score = (
                    0
                    if rank is None
                    else ranking.points(terms, title, body, AND_V3_RULES[matcher])
                )
                matches.append((score, row))
        else:
            score = prefix_score(words, row["title"], row["body"])
            if score is not None:
                matches.append((score, row))
    matches.sort(
        key=lambda match: (
            -match[0],
            -published_at(match[1]).timestamp(),
            match[1]["id"],
        )
    )
    results = [to_announcement(row) for _, row in matches[:limit]]
    if excerpt is not None:
        # excerpt_v2_centred (accuracy-phase.md (e)); window imports this module.
        from archways_assistant import window

        if excerpt not in window.EXCERPTS or matcher not in AND_V3_RULES:
            raise ValueError("excerpt_v2_centred needs an and_v3-rules matcher")
        if question is None:
            raise ValueError("excerpt_v2_centred needs the question")
        for result, (_, row) in zip(results, matches[:limit], strict=True):
            result["excerpt"] = window.centred_excerpt(
                row["body"], question, arguments["query"], matcher
            )
    return results
