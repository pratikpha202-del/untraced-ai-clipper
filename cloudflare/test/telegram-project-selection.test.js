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

import { chooseLatestProjectId, buildStatusIdentityLines } from "../src/telegram.js";

test("explicitly selected older project remains active when a newer project exists", () => {
  assert.equal(chooseLatestProjectId(
    { project_id: "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6", created_at: "2026-12-06T04:31:50.000Z" },
    { project_id: "jobe-bellingham-newer-project", created_at: "2026-12-10T01:00:00.000Z" }
  ), "20261206T043150Z-ik-adhuri-kahani-horor-story-492a5ae6");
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

test("status output identifies the selected project and the time the command was checked", () => {
  assert.deepEqual(buildStatusIdentityLines(
    { project_id: "project-current" },
    "2026-12-10T10:00:00.000Z"
  ), [
    "Project ID: project-current",
    "Status checked: 2026-12-10T10:00:00.000Z"
  ]);
});

test("status identity output remains explicit when the project id is unavailable", () => {
  assert.deepEqual(buildStatusIdentityLines(null, "2026-12-10T10:00:00.000Z"), [
    "Project ID: unknown",
    "Status checked: 2026-12-10T10:00:00.000Z"
  ]);
});
