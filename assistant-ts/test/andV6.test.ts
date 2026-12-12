// and_v6 (v3 phase, synonyms v4 with whole-word keys) against the hand-written
// tests/vectors/and_v6_vectors.json.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { runAndV6Vectors, type AndV6VectorFile } from "../src/andV6Vectors.ts";
import { queryGroups } from "../src/search.ts";
import { SYNONYMS_V3, SYNONYMS_V4, WHOLE_WORD_V4 } from "../src/searchData.ts";

const path = fileURLToPath(new URL("../../../../tests/vectors/and_v6_vectors.json", import.meta.url));
const file: AndV6VectorFile = JSON.parse(readFileSync(path, "utf8"));

test("the and_v6 vector file is the expected format", () => {
  assert.equal(file.format, "archways and_v6 vectors v1");
  assert.equal(file.matcher, "and_v6");
  assert.equal(file.cases.length, 13);
});

test("runAndV6Vectors reports every vector passing under and_v6 and and_v5", () => {
  const report = runAndV6Vectors(file);
  assert.deepEqual(report.failures, []);
  assert.equal(report.total, 26);
});

test("SYNONYMS_V4 is SYNONYMS_V3 plus 48 terms; only semestre changes; 20 whole-word keys", () => {
  const changed = Object.keys(SYNONYMS_V3).filter(
    (key) => JSON.stringify(SYNONYMS_V3[key]) !== JSON.stringify(SYNONYMS_V4[key]),
  );
  assert.deepEqual(changed, ["semestre"]);
  assert.equal(Object.keys(SYNONYMS_V4).length - Object.keys(SYNONYMS_V3).length, 48);
  assert.equal(WHOLE_WORD_V4.length, 20);
});

test("a whole-word key moves to the whole-word list", () => {
  assert.deepEqual(queryGroups("sem", SYNONYMS_V4), [[["first term", "second term", "special term"], ["sem"]]]);
  assert.deepEqual(queryGroups("sem", SYNONYMS_V3), [[["sem"], []]]);
});
