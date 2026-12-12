/**
 * The and_v3 matcher on the phone (ADR 0006): a port of fakebackend.py's
 * and_v3 and feedindex.search_feed().
 *
 * - The query is lowercased (toLowerCase) and split on PY_SPACE (Python's
 *   str.isspace()); STOPWORDS are dropped. No words left: no results.
 * - Each word is a group: the word and its SYNONYMS match as substrings of
 *   the lowercased title or plain-text body; the plural alternative
 *   (pluralAlternative) matches only as a whole word. OR within a group,
 *   AND across groups.
 * - Window: now - days <= published <= now (days default DAYS_DEFAULT).
 * - Order: newest published first, then id ascending; pinned is ignored.
 *   With a score (rank.ts rankScorer, rank_v1), higher score first, then
 *   that order. Then limit (default LIMIT_DEFAULT): the cut comes after.
 *
 * Word characters are "_", Unicode letters (L*) and decimal digits (Nd),
 * judged per code point by WORD_RANGES, generated from Python's unicodedata,
 * so the engine's own Unicode data never decides. Documented gap:
 * toLowerCase() can differ from Python's str.lower() for some non-ASCII text.
 */

import { checkArguments } from "./contract.ts";
import type { Announcement } from "./render.ts";
import { countCodePoints } from "./plaintext.ts";
import {
  DAYS_DEFAULT,
  LIMIT_DEFAULT,
  PY_SPACE,
  STOPWORDS,
  SYNONYMS,
  SYNONYMS_V2,
  SYNONYMS_V3,
  SYNONYMS_V4,
  WHOLE_WORD_V4,
  WORD_RANGES,
} from "./searchData.ts";

/**
 * and_v3, or and_v4 = and_v3's rules with SYNONYMS_V2 (accuracy-phase.md (c)),
 * or and_v5 = and_v3's rules with SYNONYMS_V3 (v2 fix (e), the Taglish lexicon v1),
 * or and_v6 = and_v3's rules with SYNONYMS_V4, where a WHOLE_WORD_V4 key matches
 * only as a whole word (docs/plans/v3-synonyms.md section 4).
 */
export type Matcher = "and_v3" | "and_v4" | "and_v5" | "and_v6";

export function synonymsFor(matcher: Matcher): { readonly [word: string]: readonly string[] } {
  if (matcher === "and_v3") return SYNONYMS;
  if (matcher === "and_v4") return SYNONYMS_V2;
  if (matcher === "and_v5") return SYNONYMS_V3;
  if (matcher === "and_v6") return SYNONYMS_V4;
  throw new Error("unknown matcher");
}

/** The keys of a synonym map that match only as whole words (and_v6; fakebackend.whole_word_keys). */
export function wholeWordKeys(synonymMap: { readonly [word: string]: readonly string[] }): readonly string[] {
  return synonymMap === SYNONYMS_V4 ? WHOLE_WORD_V4 : [];
}

/** One indexed feed item. */
export interface IndexRow {
  announcement: Announcement;
  /** Lowercased title and lowercased whole plain-text body, for matching. */
  title: string;
  body: string;
  /** The whole plain-text body, original case (excerpt_v2_centred's window). */
  plain: string;
  publishedMs: number;
}

const DAY_MS = 86400000;

const PY_SPACE_SET: { [ch: string]: boolean } = {};
for (const code of PY_SPACE) PY_SPACE_SET[String.fromCharCode(code)] = true;

/** "_", L* or Nd, by the generated WORD_RANGES (Python's Unicode data). */
export function isWordChar(codePoint: number): boolean {
  let low = 0;
  let high = WORD_RANGES.length / 2 - 1;
  while (low <= high) {
    const mid = (low + high) >> 1;
    if (codePoint < WORD_RANGES[2 * mid]) high = mid - 1;
    else if (codePoint > WORD_RANGES[2 * mid + 1]) low = mid + 1;
    else return true;
  }
  return false;
}

/** The word without its trailing "s" if eligible (fakebackend.plural_alternative). */
export function pluralAlternative(word: string): string | null {
  if (countCodePoints(word) < 5 || word.slice(-1) !== "s") return null;
  const end2 = word.slice(-2);
  if (end2 === "ss" || end2 === "us" || end2 === "is") return null;
  const stem = word.slice(0, -1);
  const first = stem.codePointAt(0);
  const last = lastCodePoint(stem);
  if (first === undefined || last === null || !isWordChar(first) || !isWordChar(last)) return null;
  return stem;
}

function lastCodePoint(text: string): number | null {
  if (text.length === 0) return null;
  const low = text.charCodeAt(text.length - 1);
  if (low >= 0xdc00 && low <= 0xdfff && text.length >= 2) {
    const high = text.charCodeAt(text.length - 2);
    if (high >= 0xd800 && high <= 0xdbff) return text.codePointAt(text.length - 2) as number;
  }
  return low;
}

/** Whether stem occurs in text with no word character just before or after it. */
export function wholeWordIn(stem: string, text: string): boolean {
  let start = text.indexOf(stem);
  while (start !== -1) {
    const end = start + stem.length;
    const before = start === 0 ? null : lastCodePoint(text.slice(0, start));
    const after = end >= text.length ? undefined : text.codePointAt(end);
    if ((before === null || !isWordChar(before)) && (after === undefined || !isWordChar(after))) return true;
    start = text.indexOf(stem, start + 1);
  }
  return false;
}

function splitPython(text: string): string[] {
  const words: string[] = [];
  let current = "";
  for (let i = 0; i < text.length; i++) {
    const ch = text.charAt(i);
    if (PY_SPACE_SET[ch] === true) {
      if (current) words.push(current);
      current = "";
    } else current += ch;
  }
  if (current) words.push(current);
  return words;
}

/**
 * and_v3 groups: [substring alternatives (the word and its synonyms), whole-word
 * alternatives ([plural alternative] or [])]. A whole_word key (and_v6) moves
 * from the first list to the front of the second.
 */
export function queryGroups(
  query: string,
  synonymMap: { readonly [word: string]: readonly string[] } = SYNONYMS,
): [string[], string[]][] {
  const out: [string[], string[]][] = [];
  const whole = wholeWordKeys(synonymMap);
  for (const word of splitPython(query.toLowerCase())) {
    if (STOPWORDS.indexOf(word) !== -1) continue;
    const synonyms = Object.prototype.hasOwnProperty.call(synonymMap, word) ? synonymMap[word] : [];
    const stem = pluralAlternative(word);
    const stems = stem === null ? [] : [stem];
    if (whole.indexOf(word) !== -1) out.push([synonyms.slice(), [word].concat(stems)]);
    else out.push([[word].concat(synonyms), stems]);
  }
  return out;
}

function matches(row: IndexRow, groups: [string[], string[]][]): boolean {
  for (const [subs, stems] of groups) {
    let hit = false;
    for (const alt of subs) if (row.title.indexOf(alt) !== -1 || row.body.indexOf(alt) !== -1) hit = true;
    for (const stem of stems) if (!hit && (wholeWordIn(stem, row.title) || wholeWordIn(stem, row.body))) hit = true;
    if (!hit) return false;
  }
  return true;
}

/**
 * search_announcements arguments -> contract results, over the index at
 * nowMs. Throws (ContractError) if the arguments break the contract.
 * windowDays replaces the checked days for the window only (window_v1's
 * fallback, fallback.ts); it never comes from the model.
 */
export function searchRows(
  rows: IndexRow[],
  args: unknown,
  nowMs: number,
  score?: (row: IndexRow) => number,
  matcher: Matcher = "and_v3",
  excerptFor?: (row: IndexRow, query: string) => string,
  windowDays?: number,
): Announcement[] {
  const checked = checkArguments(args);
  const days = checked.days === undefined ? DAYS_DEFAULT : checked.days;
  const limit = checked.limit === undefined ? LIMIT_DEFAULT : checked.limit;
  const groups = queryGroups(checked.query, synonymsFor(matcher));
  if (groups.length === 0) return [];
  const since = nowMs - (windowDays === undefined ? days : windowDays) * DAY_MS;
  const found = rows.filter((row) => row.publishedMs <= nowMs && row.publishedMs >= since && matches(row, groups));
  const scores: Map<IndexRow, number> = new Map();
  if (score !== undefined) for (const row of found) scores.set(row, score(row));
  found.sort((a, b) => {
    if (score !== undefined) {
      const sa = scores.get(a) as number;
      const sb = scores.get(b) as number;
      if (sa !== sb) return sb - sa;
    }
    if (a.publishedMs !== b.publishedMs) return b.publishedMs - a.publishedMs;
    const ia = a.announcement.id;
    const ib = b.announcement.id;
    return ia < ib ? -1 : ia > ib ? 1 : 0;
  });
  const cut = found.slice(0, limit);
  if (excerptFor === undefined) return cut.map((row) => row.announcement);
  return cut.map((row) => {
    const a = row.announcement;
    return {
      id: a.id,
      title: a.title,
      excerpt: excerptFor(row, checked.query),
      office: a.office,
      priority: a.priority,
      year_level: a.year_level,
      posted_at: a.posted_at,
    };
  });
}
