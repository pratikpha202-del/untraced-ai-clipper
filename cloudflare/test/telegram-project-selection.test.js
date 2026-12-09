import test from "node:test";
import assert from "node:assert/strict";
import { canSelectProjectForProduction } from "../src/telegram.js";

test("images_ready projects remain selectable for diagnosis when legacy script metadata is absent", () => {
  assert.equal(canSelectProjectForProduction({ status: "images_ready", script: {} }), true);
});

test("upstream projects still require an explicitly approved script", () => {
  assert.equal(canSelectProjectForProduction({ status: "voice_ready", script: { status: "pending" } }), false);
  assert.equal(canSelectProjectForProduction({ status: "voice_ready", script: { status: "approved" } }), true);
});

test("unrecognized and missing project states are never selectable", () => {
  assert.equal(canSelectProjectForProduction({ status: "cancelled", script: { status: "approved" } }), false);
  assert.equal(canSelectProjectForProduction(null), false);
});
