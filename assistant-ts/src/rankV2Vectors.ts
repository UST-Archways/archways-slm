/**
 * Runs the hand-written tests/vectors/rank_v2_vectors.json against the port
 * (matcher and_v6; rank_v2 and rank_v1), without node APIs, so the same check
 * runs under node and the Hermes CLI. v3 phase (docs/plans/v3-synonyms.md section 5).
 */

import { feedRow, parsePublishedAt } from "./feed.ts";
import { rankScorer, rowPoints, termsFor, type RankVersion } from "./rank.ts";
import { searchRows, synonymsFor, type IndexRow } from "./search.ts";

interface RankV2Expectation {
  terms: { words: string[]; ordinals: number[]; dates: string[]; numbers: string[]; possible: number };
  expected_ids: string[];
  expected_points: number[];
}

export interface RankV2VectorFile {
  format: string;
  rank: string;
  matcher: string;
  now: string;
  details: unknown[];
  cases: { name: string; question: string; arguments: unknown; rank_v2: RankV2Expectation; rank_v1: RankV2Expectation }[];
}

export interface RankV2VectorReport {
  total: number;
  passed: number;
  failed: number;
  failures: string[];
}

export function runRankV2Vectors(file: RankV2VectorFile): RankV2VectorReport {
  const failures: string[] = [];
  let total = 0;
  const parsedNow = parsePublishedAt(file.now);
  const atMs = parsedNow === null ? NaN : parsedNow.ms;
  const r2Rows: IndexRow[] = [];
  const r2ById: { [id: string]: IndexRow } = {};
  for (const detail of file.details) {
    const mapped = feedRow(detail);
    if (mapped === null) continue;
    r2Rows.push(mapped.row);
    r2ById[mapped.row.announcement.id] = mapped.row;
  }
  const versions: RankVersion[] = ["rank_v2", "rank_v1"];
  for (const c of file.cases) {
    for (const rank of versions) {
      total++;
      const expected = rank === "rank_v2" ? c.rank_v2 : c.rank_v1;
      const terms = termsFor(rank, c.question);
      const gotTerms = {
        words: terms.words,
        ordinals: terms.ordinals,
        dates: terms.dates,
        numbers: terms.numbers,
        possible: terms.possible,
      };
      let ids: string[] | null = null;
      try {
        ids = searchRows(r2Rows, c.arguments, atMs, rankScorer(rank, c.question, "and_v6"), "and_v6").map((a) => a.id);
      } catch (error) {
        ids = null;
      }
      const points = ids === null ? null : ids.map((id) => rowPoints(terms, r2ById[id], synonymsFor("and_v6")));
      const ok =
        JSON.stringify(gotTerms) === JSON.stringify(expected.terms) &&
        JSON.stringify(ids) === JSON.stringify(expected.expected_ids) &&
        JSON.stringify(points) === JSON.stringify(expected.expected_points);
      if (!ok) failures.push(rank + " " + c.name);
    }
  }
  return { total: total, passed: total - failures.length, failed: failures.length, failures: failures };
}
