/**
 * Runs the hand-written tests/vectors/and_v6_vectors.json against the port
 * (and_v6 and and_v5, rank_v1 on), without node APIs, so the same check runs
 * under node and the Hermes CLI. v3 phase (docs/plans/v3-synonyms.md section 4).
 */

import { feedRow, parsePublishedAt } from "./feed.ts";
import { questionTerms, rankScorer, rowPoints } from "./rank.ts";
import { searchRows, synonymsFor, type IndexRow, type Matcher } from "./search.ts";

interface AndV6Expectation {
  expected_ids: string[];
  expected_points: number[];
}

export interface AndV6VectorFile {
  format: string;
  matcher: string;
  now: string;
  details: unknown[];
  cases: {
    name: string;
    question: string;
    arguments: unknown;
    collision?: string;
    and_v6: AndV6Expectation;
    and_v5: AndV6Expectation;
  }[];
}

export interface AndV6VectorReport {
  total: number;
  passed: number;
  failed: number;
  failures: string[];
}

export function runAndV6Vectors(file: AndV6VectorFile): AndV6VectorReport {
  const failures: string[] = [];
  let total = 0;
  const parsedNow = parsePublishedAt(file.now);
  const atMs = parsedNow === null ? NaN : parsedNow.ms;
  const v6Rows: IndexRow[] = [];
  const v6ById: { [id: string]: IndexRow } = {};
  for (const detail of file.details) {
    const mapped = feedRow(detail);
    if (mapped === null) continue;
    v6Rows.push(mapped.row);
    v6ById[mapped.row.announcement.id] = mapped.row;
  }
  const v6Matchers: Matcher[] = ["and_v6", "and_v5"];
  for (const c of file.cases) {
    const terms = questionTerms(c.question);
    for (const matcher of v6Matchers) {
      total++;
      const expected = matcher === "and_v6" ? c.and_v6 : c.and_v5;
      let ids: string[] | null = null;
      try {
        ids = searchRows(v6Rows, c.arguments, atMs, rankScorer("rank_v1", c.question, matcher), matcher).map(
          (a) => a.id,
        );
      } catch (error) {
        ids = null;
      }
      const points = ids === null ? null : ids.map((id) => rowPoints(terms, v6ById[id], synonymsFor(matcher)));
      const ok =
        JSON.stringify(ids) === JSON.stringify(expected.expected_ids) &&
        JSON.stringify(points) === JSON.stringify(expected.expected_points);
      if (!ok) failures.push(matcher + " " + c.name);
    }
  }
  return { total: total, passed: total - failures.length, failed: failures.length, failures: failures };
}
