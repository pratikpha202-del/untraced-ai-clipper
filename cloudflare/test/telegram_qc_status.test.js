import test from "node:test";
import assert from "node:assert/strict";
import { normalizeCharacterQcCheck } from "../src/telegram.js";

test("normalizes boolean and textual QC passes", () => {
  assert.equal(normalizeCharacterQcCheck(true), "pass");
  assert.equal(normalizeCharacterQcCheck("pass"), "pass");
  assert.equal(normalizeCharacterQcCheck(" PASS "), "pass");
});

test("keeps explicit failures and unknown QC values non-passing", () => {
  assert.equal(normalizeCharacterQcCheck(false), "fail");
  assert.equal(normalizeCharacterQcCheck("fail"), "fail");
  assert.equal(normalizeCharacterQcCheck(null), "unknown");
  assert.equal(normalizeCharacterQcCheck("uncertain"), "unknown");
});
