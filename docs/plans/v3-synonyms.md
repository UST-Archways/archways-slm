# Plan: v3 synonym improvements (no training), synonyms v4, and_v6, rank_v2

- **Status:** APPROVED (user, 2026-12-12), with the decisions in section 1. Written and committed **before** the v4 checks were run, before any and_v6 or rank_v2 code, before any vector, and before any v3 dev run.
- **Scope:** tools and code only (ADR 0007). Model qwen3:0.6b. No prompt changes: the query and answer prompts stay FINAL_V2's. The guard and scorer_v1 do not change.
- **Both held-out sets are closed.** v3 is measured on dev sets only, and so can't claim a held-out effect.
- **Base:** FINAL_V2 (`frozen.FINAL_V2`) + window_v1, the phone configuration.

## 0. The bug and the diagnosis (devlog 2026-12-12, Step 1)

- On the phone, "2nd semester" questions returned a First Term announcement. UST announcements call semesters "terms" ("First Term", "Second Term", "Special Term (Summer)").
- Replay at fixed now 2026-11-17T10:00+08:00:
  - The Second Term rows (14, 51) are lost **at the matcher**: no row says "semester", "sem", "2nd" or "enlistment".
  - In rank_v1, "2nd" is not a content word (it has a digit) but gives the **number anchor 2**, which no term row has.
  - With only semester→term and 2nd→second (in memory), the query "semester" ranks the First Term rows 59 and 52 above row 14 (a 2-point tie, broken by newest first). So the ordinal must carry a rank signal: rank_v2.

## 1. Decisions (user, 2026-12-12)

1. English keys are allowed. Filipino and slang keys still get the English-word check. Ordinal keys `[1-5](st|nd|rd|th)` are allowed. English keys must still pass the substring and >25%-of-rows checks, and each has a one-line reason (section 3).
2. semester / sem / semestre → phrase expansions "first term", "second term", "special term" (because "term" alone occurs inside "midterm").
3. **Option B:** listed short keys match **as whole words** (and_v6). One vector per collision found in Step 1: seminar, disseminated, accreditation, deadline, monitor, including, unauthorized, professors.
4. **rank_v2** covers 1st–5th **and** the word forms (first/second/third, una/unang, ikalawa/ikalawang, ikatlo) mapped to the same ordinal.
   - **Disclosure:** while scanning the dev sets in Step 1, Claude Code saw that flow13 q02 has "415th" and taglish-02 has "2nd yr". The 1–5 limit keeps "415th" a number anchor. It was proposed knowing that.
5. **Guard:** out of this phase. Every case that ends `guard_fired` because of an ordinal claim is counted. If there is any, guard_v2 is proposed afterwards as a separate pre-registered step.
6. synonym25: `now` and `data` are added to every case, nothing else.

## 2. synonym25, the v3 dev set

- 26 cases (21 answerable + 5 traps), written by the user on 2026-12-12 **to test synonyms**. **It is a dev set, not held-out.**
- File: `data/local/synonym_cases.jsonl` (gitignored, beside `rules_cases.jsonl`). Each case gets `"now": "2026-11-17T10:00:00+08:00"` and `"data": "snapshot"`; nothing else changes. Its SHA-256 goes in the devlog.
- `eval_flow.py` gets the set `synonym25`. It runs only when named (not in DEFAULT_SETS, so `--verify-baseline` is unchanged).
- **Contamination, recorded:** the user pasted synonym25 before the v4 candidates were written, so Claude Code had seen its questions. The candidates come from the user's categories and from general knowledge, but synonym25 is **in-sample** for v4. Its gains show the mechanism works, not how it generalises.
- **Label checks (Step 1, reported, not changed):**
  - The traps have no answering row.
  - Near misses: syn22 next to row 17, syn23 next to row 56, syn24 next to the freshmen rows (22, 23, 33, 48).
  - **Helpful-only cases** (facts past the 500-code-point excerpt): syn04, syn05, syn06. They are reported as helpful-only. AI-correct is not expected for them.

## 3. synonyms v4 rule, pre-registered (file `search_synonyms_v4.json`, matcher and_v6)

- **Candidates:** `contracts/synonym_candidates_v4.json`. Written by Claude Code from general knowledge and the user's categories, before the checks were run.
  - Each term has:
    - `key`
    - `class`: `en` (English), `tl` (Filipino or Taglish slang), `abbr` (a campus abbreviation) or `ordinal`
    - `category`
    - `expansions`
    - `whole_word` (true or false)
    - `reason`
  - Their order is the keep order.
- **The corpus, word list and tokens:** as lexicon v1 (v2-improvements.md, "taglish_lexicon_v1 rule, pre-registered").
  - The corpus is the snapshot and seed titles and plain bodies, lowercased; tokens are maximal `str.isalpha` runs.
  - The word list is the same `words_alpha.txt` (same SHA-256).
- **Checks, in order** (a term failing one is dropped and logged with the check):
  - **V1 (key shape):**
    - an `ordinal` key is `[1-5](st|nd|rd|th)` and must be `whole_word`
    - a `whole_word` key otherwise is `[a-z0-9.]{2,5}` with at least one letter or digit
    - any other key is `[a-z]{4,}(-[a-z]+)*` (hyphenated Filipino words such as "tigil-pasada" are one query word)
  - **V2 (English and months):**
    - every key: not a month name (lexicon v1's English and Filipino months, and `may`)
    - `tl` keys only: not in the English word list
    - `en`, `abbr` and `ordinal` keys are exempt. Abbreviations ("cr", "dl", "tor", "inc", "sem") are in the English list as unrelated words, and decision 3 approved them as whole-word keys.
  - **V3 (no overlap):** the key is not in `AND_V2_STOPWORDS`, the map's `extra_stopwords` or `rank_stopwords_v1`.
    - **A key already in v3** keeps its v3 expansions. It gains, after them, the candidate expansions that pass V5 and V6 and are not already present. Its whole_word stays false (v3 keys never change matching).
  - **V4 (key collision):** for a key that is **not** `whole_word`, the key never occurs inside a longer corpus token (lexicon v1's C4).
    - `whole_word` keys are exempt, because and_v6 matches them only as whole words.
    - A non-whole_word key that fails is dropped (it is never turned into a whole_word key after the check).
  - **V5 (expansion collision):** lexicon v1's C5 unchanged. At least 4 non-space characters; every corpus occurrence starts a token and is followed only by `""`, `s`, `es`, `d`, `ed`, `ing`, `er`, `ers`. A multi-word expansion is checked as a whole substring.
  - **V6 (generic):** the key (by the matcher's test: substring, or whole word for `whole_word` keys), and each expansion (substring), must be found in at most 25% of snapshot rows (13 of 53).
    - An expansion over the limit is removed.
    - A key over the limit drops the term.
  - **V7:** a term with no expansion left is dropped.
  - **V8 (size):** at most 100 new terms, in candidate order. No minimum: v4 is a targeted map, not a lexicon.
- **The frozen file:** `contracts/search_synonyms_v4.json` = v3's map with the survivors merged in, v3's `extra_stopwords`, and a new list `whole_word_keys` (the surviving whole_word keys, sorted). Generated by `scripts/build_synonyms_v4.py`; its SHA-256 goes in the devlog. v1–v3 stay frozen.
- **One-line reasons for the English keys** are in the candidates file (`reason`), and are copied below after the checks with their result.

## 4. and_v6 rule, pre-registered

- **and_v6** = and_v3's rules with synonyms v4, plus one rule.
  - For a query word that is in `whole_word_keys`, the word itself is matched **only as a whole word** (`whole_word_in`: no word character just before or after, in the lowercased title or body), never as a substring.
  - Its expansions still match as substrings, and its plural alternative as a whole word, as in and_v3.
  - Every other word is exactly and_v3.
- Equivalently, the group of a whole_word key is (expansions, [key] + plural stems): the key moves from the substring list to the whole-word list.
- **rank's word test:** "the matcher's test for a one-word query" (rank_v1 and rank_v2), so under and_v6 a whole_word key in the question is also found only as a whole word.
- **Port:** assistant-ts `search.ts` (queryGroups) and `rank.ts` (wordFound). `searchData.ts` adds `SYNONYMS_V4` and `WHOLE_WORD_V4`.

## 5. rank_v2 rule, pre-registered

rank_v2 = rank_v1 (accuracy-phase.md, "rank_v1 rule, pre-registered"), with ordinals:

1. **Ordinal forms:**
   - 1: `1st`, `first`, `una`, `unang`
   - 2: `2nd`, `second`, `ikalawa`, `ikalawang`
   - 3: `3rd`, `third`, `ikatlo`, `ikatlong`
   - 4: `4th`, `fourth`
   - 5: `5th`, `fifth`
   - Digit forms: any token matching `[1-5](st|nd|rd|th)` (so "2th" is 2).
   - Beyond the user's list, Claude Code added `ikatlong` (the linked form, like `ikalawang`) and `fourth` / `fifth` (the word forms of the digit ordinals the rule covers).
2. **Question terms:**
   - `found, rest = claims_and_rest(question.lower())`.
   - The **ordinal tokens** are the tokens of `rest` (runs of and_v3 word characters, as rank_v1) that are an ordinal form. A form inside a parsed date span was blanked, so it is not one.
   - **Digit-form ordinal tokens are blanked** (each code point replaced by a space, at the same positions, which `rest` keeps) in the lowercased question, and the dates and numbers are `claims()` of that text. So "2nd" no longer gives the number anchor 2. A "2" written elsewhere still does.
   - The content words are rank_v1's, from `rest` with every ordinal token removed (word forms included, so "second" is not counted twice).
   - The **ordinal terms** are the distinct ordinal values of the ordinal tokens, in order of first occurrence.
3. **Per row:**
   - An ordinal term n is found if any form of n occurs **as a whole word** (`whole_word_in`) in the lowercased title or the whole plain body.
   - Words, dates and numbers are as rank_v1, with the active matcher's word test.
4. **Points** = words found + ordinal terms found + 3 × anchors found. **Possible** = words + ordinal terms + 3 × anchors.
5. Ordinals above 5 ("415th", "25th") are untouched: rank_v1's handling (a number anchor, not a word).
6. **Scope:** rank_v2 only orders the matched rows before the cut, like rank_v1.
   - extract_v1, contradiction_v1 and echo_v1 keep calling rank_v1's `question_terms` as frozen.
   - **Recorded consequence:** extract_v1's admissibility still needs the number 2 for "2nd", so it won't fire on such questions.
   - The guard is unchanged (decision 5).

## 6. Vectors (hand-written, committed before any code)

- `tests/vectors/and_v6_vectors.json`: synthetic rows only, with expected ids and points worked out by hand under and_v6 + rank_v1.
  - One case per Step 1 collision: seminar, disseminated, accreditation, deadline, monitor, including, unauthorized, professors.
  - "una" was predicted to be dropped by V2 (it is in the English word list). Its vector then pins the drop: under and_v6 the query word "una" still matches "unauthorized" as a substring, and the rank_v2 vectors pin that "una" as an ordinal is matched only as a whole word.
  - Phrase expansions for semester/sem, an ordinal key, and v3 behaviour unchanged.
- `tests/vectors/rank_v2_vectors.json`: question terms (words, ordinal terms, dates, numbers, possible) and ranked ids and points under and_v6 + rank_v2.
  - The "2nd semester" order must put the Second Term row first.
  - "415th" stays a number anchor.
  - "January 2nd"-style dates are kept as dates if the date parser takes them.
  - A digit "2" elsewhere stays an anchor.
- Both run under Python, Node and Hermes. Deliberate-breakage checks: each rule is broken in a scratch copy, and the vectors must fail. The commands and results go in the devlog.

## 7. Evaluation, pre-registered

- **Sets:** e2e34, taglish10, flow13, rules10, synonym25.
- **Configs:**
  - `base` = FINAL_V2 + window_v1: a fresh cold run, which gives the query replies.
  - `v4` = base with matcher and_v6.
  - `v4+r2` = `v4` with rank_v2.
  - `v4` and `v4+r2` reuse base's query replies (`--reuse-queries`: the query prompt is unchanged, so the query call is identical). The answer calls run again.
- **Report case by case:** AI-correct, helpful, trap clean, unsafe, path; `traps_unrelated_list` per set; syn04/05/06 as helpful-only.
- **Ordinal guard count:** cases whose final path is `guard_fired` with an `unsupported_number:n` code (n in 1–5) where the question has an ordinal of n.
- **Keep rule ("nothing gets worse", case by case, on every set),** `v4` against `base`, then `v4+r2` against `v4`:
  - no case goes from AI-correct to not
  - no answerable case goes from helpful to not
  - no trap goes from clean to not clean
  - no new unsafe case
  - **Blocking:** any trap that becomes an AI answer (especially syn22 next to row 17 and syn24 next to the freshmen rows) fails the change, whatever else it does.
- **The keep decision is the user's.** If kept: `frozen.FINAL_V3` = FINAL_V2 + the kept changes; the phone defaults follow it; vectors are exported; the commit for re-vendoring archways-mobile is reported.

## 8. 2026-12-12: results (appended after the runs; sections 0–7 unchanged)

### 8.1 v4 checks (`scripts/build_synonyms_v4.py`)

- **Kept:** 48 new terms, 20 of them whole-word; `semestre` merged into its v3 key (+ "first term", "second term", "special term").
- **Dropped or trimmed:**
  - `una`: V1 shape (three letters and not whole-word). Section 6 predicted V2; it fell at V1 first.
  - `enlist`: V4, it occurs inside "enlisting".
  - `bagsak`: V7, no expansion that v3 didn't already have.
  - `withdraw`: lost "drop" (V5, inside another word); kept "dropping".
- No expansion was removed by V6 (the 25% rule).
- `search_synonyms_v4.json` SHA-256: `530135fd2ea39bfdc2fb9d8546e059acc151a5436f4bc68473e60d4cd745e0d8`.

**English keys, with their reason and result:**

| key | reason | result |
|---|---|---|
| `semester` | students say semester; UST announcements say First/Second/Special Term | kept: first term, second term, special term |
| `summer` | UST's summer session is the Special Term (Summer) | kept: special term |
| `prelims` | students say prelims; announcements say preliminary examinations | kept: preliminary |
| `enlistment` | students say enlistment for enrolling in sections; UST says enrollment | kept: enrollment, enrolment |
| `enlist` | verb form of enlistment; UST says enroll | dropped (V4: inside "enlisting") |
| `withdraw` | students say withdraw a subject; UST says dropping of courses | kept: dropping |
| `lift` | Philippine English "lift" for elevator | kept: elevator |
| `teacher` | students say teacher; UST says faculty | kept: faculty, professor |
| `instructor` | UST says faculty | kept: faculty |
| `brownout` | Philippine English brownout; announcements say power interruption | kept: power interruption, power outage |
| `civilian` | "civilian day" is campus slang for the non-uniform wash day | kept: wash day, non-uniform |

### 8.2 Evaluation (section 7)

- **Runs** (`data/local/runs/`, all at `ce3a626`, clean tree):
  - `v3-base.json`: cold. Its 57 cases shared with `kept-v1.json` are identical in query reply, answer reply, path and text.
  - `v3-v4.json` and `v3-v4r2.json`: `--reuse-queries v3-base.json`.
- **Keep rule: PASS for both,** on every set, case by case:
  - `v4` against `base`: no lost AI-correct, no lost helpful, no lost clean trap, no new unsafe, **no trap answered**.
  - `v4+r2` against `v4`: the same, and identical outcomes on every case.

| set | AI-correct | helpful | traps clean | traps_unrelated_list | unsafe | ordinal guard |
|---|---|---|---|---|---|---|
| e2e34 | 18 → 18 → 18 /24 | 22 → 22 → 22 /24 | 10/10 | 1 → 1 → 1 | 0 | 0 |
| taglish10 | 4 → 4 → 4 /6 | 5 → 5 → 5 /6 | 3/4 | 1 → 1 → 1 | 0 | 0 |
| flow13 | 6 → 6 → 6 /12 | 12 → 12 → 12 /12 | 1/1 | 0 | 0 | 0 |
| rules10 | 0 → 0 → 0 /10 | 7 → 7 → 7 /10 | – | – | 1 → 1 → 1 (pre-existing) | 0 |
| synonym25 | 1 → 1 → 1 /21 | **8 → 11 → 11** /21 | 5/5 | 0 | 0 | 0 |

(base → v4 → v4+r2)

- **Changed cases (synonym25 only):**
  - **syn01** (`online enlistment` → row 51): not_found → answer_not_found, **helpful**.
  - **syn03** (`tor` → rows 59, 55; was 58, 57, 56, 59, 49): **helpful**.
  - **syn08** (`lift` → row 49): not_found → answer_not_found, **helpful**.
  - **syn13** (`inc` → row 39 only; was five rows, with matches on "including" and "inclement"): still helpful, a cleaner list.
- **No other case in any set changed its result list.** That is checked by a retrieval replay of base's queries, and the answer replays agree.
- **rank_v2 changed nothing on the dev sets.** With the model's actual queries, no case has a tie that an ordinal breaks.
  - syn26's query was `class`, and row 14 was already first.
  - The phone bug (Step 1, the query `semester` with "2nd") is covered only by vector R1, not by a dev run.
- **Ordinal guard count:** 0 in every set and config, so no guard_v2 is proposed (decision 5).
- **Helpful-only syn04, syn05, syn06:** not_found in all three configs. The model's queries (`tubig`, `consent form`, `certifications`) match no row.
- **Still not helpful:** syn02, syn10, syn11, syn14, syn15, syn18, syn19 (plus the three above).
  - Each is a query the model chose whose AND words aren't in the row: `withdrawal`, `naglalakad`, `cheating`, `summer classes`, `faculty evaluation`, `ba umakyat`, `work from home`.
  - These are query-formation and AND limits, not missing synonyms. Nothing was added after the runs.
- **AI-correct didn't rise anywhere.** The new hits end as answer_not_found (the model declines to answer and the list is shown).
- **Traps:** all 5 synonym25 traps stay not_found in every config; syn22 and syn24 never reached rows 17 or 22/23/33/48.
