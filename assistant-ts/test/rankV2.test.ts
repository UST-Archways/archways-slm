// rank_v2 (v3 phase, ordinals) against the hand-written tests/vectors/rank_v2_vectors.json.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { questionTerms, rankScorer, termsFor } from "../src/rank.ts";
import { runRankV2Vectors, type RankV2VectorFile } from "../src/rankV2Vectors.ts";

const path = fileURLToPath(new URL("../../../../tests/vectors/rank_v2_vectors.json", import.meta.url));
const file: RankV2VectorFile = JSON.parse(readFileSync(path, "utf8"));

test("the rank_v2 vector file is the expected format", () => {
  assert.equal(file.format, "archways rank_v2 vectors v1");
  assert.equal(file.cases.length, 8);
});

test("runRankV2Vectors reports every vector passing under rank_v2 and rank_v1", () => {
  const report = runRankV2Vectors(file);
  assert.deepEqual(report.failures, []);
  assert.equal(report.total, 16);
});

test("rank_v1 terms are unchanged and carry no ordinals", () => {
  assert.deepEqual(termsFor("rank_v1", "the 2nd sem"), questionTerms("the 2nd sem"));
  assert.deepEqual(questionTerms("the 2nd sem").ordinals, []);
});

test("an unknown rank version is refused", () => {
  assert.throws(() => rankScorer("rank_v3" as never, "q"));
});
