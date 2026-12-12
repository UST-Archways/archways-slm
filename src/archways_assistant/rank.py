"""rank_v1: rank matched rows by overlap with the raw question, before the cut.

The rule is docs/plans/accuracy-phase.md, "rank_v1 rule, pre-registered"
(2026-11-14), checked by the hand-written tests/vectors/rank_vectors.json.
assistant-ts ports it (src/rank.ts).

- Question anchors: claims(question lowercased): its dates, and its numbers
  (a date's year is a number, its day is not).
- Question content words: the lowercased question with parsed dates blanked,
  split into runs of and_v3 word characters; tokens with a digit, tokens of
  one code point, AND_V2_STOPWORDS and rank_stopwords_v1 dropped; first
  occurrence kept, in order.
- Per row (lowercased title and whole plain-text body): a word is found by
  the matcher's test for a one-word query; a date anchor is found in
  claims(title + "\\n" + body).dates; a number anchor in
  merged_claims([title + "\\n" + body]).numbers.
- points = words found + 3 x anchors found; possible = words + 3 x anchors.

rank_v2 (docs/plans/v3-synonyms.md section 5, pre-registered 2026-12-12;
tests/vectors/rank_v2_vectors.json) is rank_v1 with ordinals:
- ORDINAL_WORDS (1-3 word forms) and digit forms [1-5](st|nd|rd|th) are the
  ordinal tokens of the question's rest (tokens inside a parsed date were
  blanked, so they are not ordinals).
- Digit-form ordinal tokens are blanked in the lowercased question before
  claims(): "2nd" no longer gives the number anchor 2.
- Ordinal tokens are not content words; their distinct values, in order of
  first occurrence, are the ordinal terms. A row has ordinal n if any form
  of n (ORDINAL_FORMS) is a whole word of its title or body.
- points = words + ordinals found + 3 x anchors; possible likewise.
"""

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from archways_assistant.e2escore import Claims, claims, claims_and_rest, merged_claims
from archways_assistant.fakebackend import (
    AND_V2_STOPWORDS,
    SYNONYMS,
    is_word_char,
    plural_alternative,
    whole_word_in,
    whole_word_keys,
)

RANKS = ("rank_v1", "rank_v2")
# rank_v2's ordinal forms (v3-synonyms.md section 5).
ORDINAL_WORDS = {
    "first": 1,
    "una": 1,
    "unang": 1,
    "second": 2,
    "ikalawa": 2,
    "ikalawang": 2,
    "third": 3,
    "ikatlo": 3,
    "ikatlong": 3,
    "fourth": 4,
    "fifth": 5,
}
DIGIT_ORDINAL = re.compile(r"[1-5](?:st|nd|rd|th)")
ORDINAL_FORMS = {
    n: tuple(f"{n}{s}" for s in ("st", "nd", "rd", "th"))
    + tuple(w for w, v in ORDINAL_WORDS.items() if v == n)
    for n in range(1, 6)
}
ANCHOR_WEIGHT = 3
_STOPWORDS_PATH = (
    Path(__file__).resolve().parents[2] / "contracts" / "rank_stopwords_v1.json"
)
_STOPWORDS_FILE = json.loads(_STOPWORDS_PATH.read_text(encoding="utf-8"))
RANK_STOPWORDS = frozenset(_STOPWORDS_FILE["filipino"] + _STOPWORDS_FILE["domain"])


@dataclass(frozen=True)
class Terms:
    words: tuple[str, ...]
    dates: frozenset[tuple[int, int]]
    numbers: frozenset[int]
    ordinals: tuple[int, ...] = ()  # rank_v2 only

    @property
    def possible(self) -> int:
        return (
            len(self.words)
            + len(self.ordinals)
            + ANCHOR_WEIGHT * (len(self.dates) + len(self.numbers))
        )


def tokens(text: str) -> list[str]:
    """Maximal runs of and_v3 word characters, in order."""
    out, current = [], []
    for ch in text:
        if is_word_char(ch):
            current.append(ch)
        elif current:
            out.append("".join(current))
            current = []
    if current:
        out.append("".join(current))
    return out


def token_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of each maximal run of and_v3 word characters, in order."""
    out, start = [], None
    for i, ch in enumerate(text):
        if is_word_char(ch):
            if start is None:
                start = i
        elif start is not None:
            out.append((start, i))
            start = None
    if start is not None:
        out.append((start, len(text)))
    return out


def ordinal_value(token: str) -> int | None:
    """rank_v2: the ordinal a token stands for, or None."""
    if DIGIT_ORDINAL.fullmatch(token):
        return int(token[0])
    return ORDINAL_WORDS.get(token)


def content_word(token: str, words: list[str]) -> bool:
    return not (
        len(token) < 2
        or any(unicodedata.category(ch) == "Nd" for ch in token)
        or token in AND_V2_STOPWORDS
        or token in RANK_STOPWORDS
        or token in words
    )


def question_terms_v2(question: str) -> Terms:
    """rank_v2's question terms (module docstring)."""
    lowered = question.lower()
    _, rest = claims_and_rest(lowered)
    chars = list(lowered)
    words: list[str] = []
    ordinals: list[int] = []
    for start, end in token_spans(rest):
        token = rest[start:end]
        value = ordinal_value(token)
        if value is None:
            if content_word(token, words):
                words.append(token)
            continue
        if value not in ordinals:
            ordinals.append(value)
        if DIGIT_ORDINAL.fullmatch(token):
            chars[start:end] = " " * (end - start)
    found = claims("".join(chars))
    return Terms(tuple(words), found.dates, found.numbers, tuple(ordinals))


def terms_for(rank: str, question: str) -> Terms:
    if rank == "rank_v1":
        return question_terms(question)
    if rank == "rank_v2":
        return question_terms_v2(question)
    raise ValueError(f"unknown rank {rank!r}")


def ordinal_found(n: int, title: str, body: str) -> bool:
    """rank_v2: any form of ordinal n is a whole word of the title or body."""
    return any(
        whole_word_in(form, title) or whole_word_in(form, body)
        for form in ORDINAL_FORMS[n]
    )


def question_terms(question: str) -> Terms:
    found, rest = claims_and_rest(question.lower())
    words: list[str] = []
    for token in tokens(rest):
        if (
            len(token) < 2
            or any(unicodedata.category(ch) == "Nd" for ch in token)
            or token in AND_V2_STOPWORDS
            or token in RANK_STOPWORDS
            or token in words
        ):
            continue
        words.append(token)
    return Terms(tuple(words), found.dates, found.numbers)


def word_found(
    word: str, title: str, body: str, synonyms: dict[str, list[str]] = SYNONYMS
) -> bool:
    """The matcher's one-word test (and_v3 rules; synonyms of the matcher in use).

    Under and_v6 a whole_word key is itself found only as a whole word.
    """
    whole = word in whole_word_keys(synonyms)
    subs = synonyms.get(word, []) if whole else [word, *synonyms.get(word, [])]
    if any(alt in title or alt in body for alt in subs):
        return True
    stems = [word] if whole else []
    stem = plural_alternative(word)
    if stem is not None:
        stems.append(stem)
    return any(whole_word_in(s, title) or whole_word_in(s, body) for s in stems)


def row_claims(title: str, body: str) -> tuple[Claims, Claims]:
    """(claims, merged_claims) of a row's lowercased title and body."""
    text = f"{title}\n{body}"
    return claims(text), merged_claims([text])


def points(
    terms: Terms, title: str, body: str, synonyms: dict[str, list[str]] = SYNONYMS
) -> int:
    own, merged = row_claims(title, body)
    words = sum(word_found(word, title, body, synonyms) for word in terms.words)
    words += sum(ordinal_found(n, title, body) for n in terms.ordinals)
    anchors = len(terms.dates & own.dates) + len(terms.numbers & merged.numbers)
    return words + ANCHOR_WEIGHT * anchors


GATES = ("gate_v1",)
GATE_THETAS = ((0, 1), (1, 4), (1, 3), (1, 2), (2, 3), (3, 4))  # fixed grid


def gate_v1(
    question: str,
    title: str,
    body: str,
    synonyms: dict[str, list[str]],
    p: int,
    q: int,
) -> bool:
    """gate_v1 (accuracy-phase.md (d)): is the top result about the question?

    title and body are the top result's lowercased title and whole body;
    synonyms are the matcher's. Passes if points x q >= p x possible for
    theta = p/q (integers only); possible 0 always passes.
    """
    if q <= 0 or p < 0:
        raise ValueError("theta must be p/q with p >= 0 and q > 0")
    terms = question_terms(question)
    if terms.possible == 0:
        return True
    return points(terms, title, body, synonyms) * q >= p * terms.possible
