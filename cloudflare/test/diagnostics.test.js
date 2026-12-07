import test from "node:test";
import assert from "node:assert/strict";
import { buildDiagnostics, collectProjectErrors } from "../src/diagnostics.js";

test("collects saved project errors without exposing unrelated data", () => {
  const errors = collectProjectErrors({
    last_production_error: { stage: "Editor Agent", message: "Render timed out" },
    production: { last_error: { message: "Provider quota" }, scenes: [{ scene: 10, qc: { status: "failed" } }] },
    render: { status: "failed", error: "Encoder exited" }
  });
  assert.equal(errors.length, 4);
  assert.match(errors[0].message, /Render timed out/);
  assert.ok(errors.some((item) => /Image QC failed/.test(item.message)));
});

test("diagnostics reports missing D1 and stale heartbeat", () => {
  const report = buildDiagnostics({
    dbOk: false,
    dbError: "binding missing",
    env: { TELEGRAM_BOT_TOKEN: "set", TELEGRAM_ALLOWED_USER_IDS: "1" },
    now: Date.parse("2026-12-07T07:00:00Z"),
    project: { project_id: "p1", topic: "Test", telegram_status: { updated_at: "2026-12-07T06:30:00Z" }, production: { scenes: [], target_scene_count: 10 } },
    detailed: true
  });
  assert.match(report, /D1 database: 🔴 unavailable/);
  assert.match(report, /Stale progress heartbeat/);
  assert.ok(report.includes("Recovery: /produce resumes"));
});

test("returns an empty list when there is no project", () => {
  assert.deepEqual(collectProjectErrors(null), []);
});
