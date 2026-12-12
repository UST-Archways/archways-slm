"""Build contracts/search_synonyms_v4.json from the synonyms v4 candidates.

Usage:
    uv run python scripts/build_synonyms_v4.py [--words PATH] [--check]

Applies the pre-registered checks V1-V8 (docs/plans/v3-synonyms.md, section
3) to contracts/synonym_candidates_v4.json, over the snapshot and the seed
(the corpus) and the English word list of lexicon v1. Prints, per dropped
term or removed expansion, the check that removed it (term words only, never
announcement text). Writes search_synonyms_v4.json = v3's map with the
survivors merged in, plus whole_word_keys; --check exits 1 if the committed
file differs.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from build_taglish_lexicon import (
    GENERIC_SHARE,
    MIN_ALT_CHARS,
    MONTHS,
    SEED,
    SNAPSHOT,
    WORDS,
    WORDS_SHA256,
    alpha_tokens,
    occurrence_ok,
)

from archways_assistant.fakebackend import AND_V2_STOPWORDS, whole_word_in
from archways_assistant.rank import RANK_STOPWORDS
from archways_assistant.snapshot import load_snapshot

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"
CANDIDATES = CONTRACTS / "synonym_candidates_v4.json"
V3 = CONTRACTS / "search_synonyms_v3.json"
V4 = CONTRACTS / "search_synonyms_v4.json"

ORDINAL_SHAPE = re.compile(r"[1-5](st|nd|rd|th)")
WHOLE_WORD_SHAPE = re.compile(r"[a-z0-9.]{2,5}")
KEY_SHAPE = re.compile(r"[a-z]{4,}(-[a-z]+)*")
CLASSES = ("en", "tl", "abbr", "ordinal")
MAX_TERMS = 100


def shape_ok(term: dict) -> bool:
    """V1."""
    key = term["key"]
    if term["class"] == "ordinal":
        return term["whole_word"] and ORDINAL_SHAPE.fullmatch(key) is not None
    if term["whole_word"]:
        return WHOLE_WORD_SHAPE.fullmatch(key) is not None and any(
            ch.isalnum() for ch in key
        )
    return KEY_SHAPE.fullmatch(key) is not None


def build(words_path: Path) -> tuple[dict, list[str]]:
    data = words_path.read_bytes()
    if hashlib.sha256(data).hexdigest() != WORDS_SHA256:
        sys.exit("the English word list's SHA-256 differs from the recorded one")
    english = {w.strip() for w in data.decode("utf-8").splitlines() if w.strip()}
    v3 = json.loads(V3.read_text(encoding="utf-8"))
    candidates = json.loads(CANDIDATES.read_text(encoding="utf-8"))["terms"]
    snapshot = load_snapshot(SNAPSHOT).rows
    seed = json.loads(SEED.read_text(encoding="utf-8"))
    corpus = [f"{r['title']}\n{r['body']}".lower() for r in snapshot + seed]
    snapshot_texts = [(r["title"].lower(), r["body"].lower()) for r in snapshot]
    limit = GENERIC_SHARE * len(snapshot_texts)
    tokens = {t for text in corpus for t in alpha_tokens(text)}
    stop = (
        set(AND_V2_STOPWORDS) | set(v3.get("extra_stopwords", [])) | set(RANK_STOPWORDS)
    )
    synonyms = {key: list(alts) for key, alts in v3["synonyms"].items()}
    log, added, merged, whole_word = [], [], [], []
    for term in candidates:
        key, cls, ww = term["key"], term["class"], term["whole_word"]
        if cls not in CLASSES:
            sys.exit(f"unknown class for {key}")
        if not shape_ok(term):
            log.append(f"drop {key}: V1 shape")
            continue
        if key in MONTHS or (cls == "tl" and key in english):
            log.append(f"drop {key}: V2 English word list or month")
            continue
        if key in stop:
            log.append(f"drop {key}: V3 stopword")
            continue
        in_v3 = key in v3["synonyms"]
        if not ww and not in_v3:
            inside = sorted(t for t in tokens if key in t and t != key)
            if inside:
                log.append(f"drop {key}: V4 inside corpus tokens {inside[:5]}")
                continue
        key_ww = ww and not in_v3
        key_rows = sum(
            (whole_word_in(key, t) or whole_word_in(key, b))
            if key_ww
            else (key in t or key in b)
            for t, b in snapshot_texts
        )
        if key_rows > limit:
            log.append(f"drop {key}: V6 key in {key_rows}/{len(snapshot_texts)} rows")
            continue
        survivors = []
        for alt in term["expansions"]:
            if len(alt.replace(" ", "")) < MIN_ALT_CHARS:
                log.append(f"  {key}: remove '{alt}': V5 shorter than 4")
                continue
            if any(
                not occurrence_ok(text, m.start(), alt)
                for text in corpus
                for m in re.finditer(re.escape(alt), text)
            ):
                log.append(f"  {key}: remove '{alt}': V5 inside another word")
                continue
            rows = sum(alt in t or alt in b for t, b in snapshot_texts)
            if rows > limit:
                log.append(
                    f"  {key}: remove '{alt}': V6 in {rows}/{len(snapshot_texts)} rows"
                )
                continue
            survivors.append(alt)
        if in_v3:
            new = [a for a in survivors if a not in synonyms[key]]
            if not new:
                log.append(f"drop {key}: V7 no new expansion for the v3 key")
                continue
            if len(added) + len(merged) >= MAX_TERMS:
                log.append(f"drop {key}: V8 beyond the first {MAX_TERMS}")
                continue
            synonyms[key] = synonyms[key] + new
            merged.append(key)
            log.append(f"merge {key}: v3 key gains {new}")
            continue
        if not survivors:
            log.append(f"drop {key}: V7 no expansion left")
            continue
        if len(added) + len(merged) >= MAX_TERMS:
            log.append(f"drop {key}: V8 beyond the first {MAX_TERMS}")
            continue
        synonyms[key] = survivors
        added.append(key)
        if ww:
            whole_word.append(key)
    v4 = {
        "$comment": (
            "Frozen synonym map for the and_v6 matcher (v3 phase, "
            "docs/plans/v3-synonyms.md section 3): search_synonyms_v3.json with "
            "the synonyms v4 candidates that survived checks V1-V8 merged in "
            "(generated by scripts/build_synonyms_v4.py). whole_word_keys match "
            "only as whole words under and_v6 (section 4). Never edit; a change "
            "is search_synonyms_v5.json."
        ),
        "name": "search_synonyms_v4",
        "matcher": "and_v6",
        "extra_stopwords": v3.get("extra_stopwords", []),
        "whole_word_keys": sorted(whole_word),
        "synonyms": synonyms,
    }
    log.append(
        f"kept {len(added)} new terms ({len(whole_word)} whole-word), "
        f"merged into {len(merged)} v3 keys"
    )
    return v4, log


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--words", type=Path, default=WORDS)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    v4, log = build(args.words)
    for line in log:
        print(line)
    text = json.dumps(v4, ensure_ascii=False, indent=1) + "\n"
    if args.check:
        if not V4.exists() or V4.read_text(encoding="utf-8") != text:
            sys.exit(f"{V4.relative_to(ROOT)} is out of date")
        print(f"{V4.relative_to(ROOT)} is up to date")
        return
    V4.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {V4.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
