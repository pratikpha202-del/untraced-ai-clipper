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

import { chooseLatestProjectId } from "../src/telegram.js";

test("newly created owned project wins over a stale latest-project pointer", () => {
  assert.equal(chooseLatestProjectId(
    { project_id: "old-project", created_at: "2026-12-05T07:00:00.000Z" },
    { project_id: "new-project", created_at: "2026-12-06T04:00:00.000Z" }
  ), "new-project");
});

test("valid pointer remains selected when it is the newest project", () => {
  assert.equal(chooseLatestProjectId(
    { project_id: "current", created_at: "2026-12-06T04:00:00.000Z" },
    { project_id: "older", created_at: "2026-12-05T07:00:00.000Z" }
  ), "current");
});

test("project lookup recovers when latest-project pointer is missing", () => {
  assert.equal(chooseLatestProjectId(null, { project_id: "newest" }), "newest");
});
