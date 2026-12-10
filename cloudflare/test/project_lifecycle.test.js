import test from "node:test";
import assert from "node:assert/strict";
import { buildSeriesPartRecord, canStartNextSeriesPart, describeActiveProject, isProjectTerminal } from "../src/project_lifecycle.js";

test("unfinished and failed stories remain active until explicitly cancelled", () => {
  for (const status of ["script_awaiting_approval", "script_approved", "production_pack_failed", "scene_generating", "images_generating", "awaiting_video_approval", "video_rejected"]) {
    assert.equal(isProjectTerminal(status), false, status);
    assert.ok(describeActiveProject({ project_id: "p1", topic: "Story", status }));
  }
});

test("approved video and explicitly cancelled projects release the new-story gate", () => {
  for (const status of ["video_approved", "awaiting_metadata_approval", "metadata_approved", "published", "completed", "cancelled", "cleanup_cancelled"]) {
    assert.equal(isProjectTerminal(status), true, status);
    assert.equal(describeActiveProject({ project_id: "p1", status }), null);
  }
});

test("active project block tells user to finish or explicitly cancel without deleting saved assets", () => {
  const block = describeActiveProject({ project_id: "p1", topic: "Lost city", status: "images_generating" });
  assert.match(block.message, /\/cancelproject/);
  assert.match(block.message, /delete honar nahit/);
});

test("series part record keeps independent script, audio and video lifecycle", () => {
  const part = buildSeriesPartRecord({ seriesId: "series-1", partNumber: 2, totalParts: 5, topic: "Lost colony", language: "Hindi", duration: "5-7" });
  assert.equal(part.part_number, 2);
  assert.equal(part.total_parts, 5);
  assert.equal(part.status, "queued");
  assert.equal(part.script_status, "not_started");
  assert.equal(part.audio_status, "not_started");
  assert.equal(part.video_status, "not_started");
  assert.equal(part.continuity_from_previous, true);
  assert.equal(part.continuity_to_next, true);
});

test("next series part cannot start until current script, audio and video are complete", () => {
  const series = { enabled: true, total_parts: 3, parts: [{ part_number: 1, status: "complete", script_status: "approved", audio_status: "ready", video_status: "approved" }] };
  assert.equal(canStartNextSeriesPart(series, 1), true);
  series.parts[0].video_status = "rendering";
  assert.equal(canStartNextSeriesPart(series, 1), false);
  series.parts[0].video_status = "approved";
  series.parts[0].audio_status = "generating";
  assert.equal(canStartNextSeriesPart(series, 1), false);
  assert.equal(canStartNextSeriesPart(series, 3), false);
});

test("invalid series part indexes are rejected", () => {
  assert.throws(() => buildSeriesPartRecord({ seriesId: "s", partNumber: 0, totalParts: 4 }), /valid series ID/);
});
