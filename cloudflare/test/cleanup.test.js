import test from "node:test";
import assert from "node:assert/strict";
import { buildCleanedProjectSnapshot, cleanupWizardStateKeys, collectCleanupProjectIds, studioRunMatchesProject } from "../src/cleanup.js";
import { isTemporaryProjectDriveAsset } from "../src/youtube_publishing.js";

test("cleanup snapshot removes project temporaries but preserves reusable character bible and rig asset references", () => {
  const assets = {
    char_1: {
      status: "ready",
      reference: { drive_file_id: "reference-file-id" },
      manifest: { drive_file_id: "manifest-file-id" },
      rig_parts: { head: { drive_file_id: "head-file-id" } }
    }
  };
  const bible = { characters: [{ character_id: "char_1", name: "A" }] };
  const row = { project_id: "project_1234567890123456", topic: "Old story", created_at: "2026-12-01T00:00:00.000Z" };
  const project = {
    owner_user_id: "12345",
    production: { character_bible: bible, character_assets: assets, scenes: [{ drive_file_id: "temporary-scene-file" }] },
    render: { variants: { "9:16": { drive_file_id: "temporary-video-file" } } },
    script: { text: "temporary script" },
    voice: { file_id: "temporary-audio-file" }
  };

  const cleaned = buildCleanedProjectSnapshot(row, project, "12345", "2026-12-10T00:00:00.000Z");
  assert.equal(cleaned.status, "cleanup_cancelled");
  assert.deepEqual(cleaned.production.character_bible, bible);
  assert.deepEqual(cleaned.production.character_assets, assets);
  assert.equal(cleaned.production.scenes, undefined);
  assert.equal(cleaned.render, undefined);
  assert.equal(cleaned.script, undefined);
  assert.equal(cleaned.voice, undefined);
  assert.equal(cleaned.cleanup.cancelled, true);
});

test("cleanup snapshot handles projects without reusable character assets", () => {
  const cleaned = buildCleanedProjectSnapshot(
    { project_id: "project_1234567890123456", topic: "No assets" },
    { production: { scenes: [{ image_prompt: "temporary" }] } },
    "12345",
    "2026-12-10T00:00:00.000Z"
  );
  assert.deepEqual(cleaned.production, {});
});

test("Drive cleanup targets only this project's temporary scene/video assets and never reusable rig assets", () => {
  const projectId = "project_1234567890123456";
  assert.equal(isTemporaryProjectDriveAsset({
    appProperties: { untraced_project_id: projectId, untraced_asset_type: "scene_image" }
  }, projectId), true);
  assert.equal(isTemporaryProjectDriveAsset({
    appProperties: { untraced_project_id: projectId, untraced_temporary: "true", untraced_aspect: "9:16" }
  }, projectId), true);
  assert.equal(isTemporaryProjectDriveAsset({
    appProperties: { untraced_project_id: projectId, untraced_asset_type: "reel_output", untraced_aspect: "9:16" }
  }, projectId), true);
  for (const type of ["reference", "reference_preview", "rig_part", "manifest"]) {
    assert.equal(isTemporaryProjectDriveAsset({
      appProperties: { untraced_project_id: projectId, untraced_asset_type: type, untraced_temporary: "false" }
    }, projectId), false);
  }
  assert.equal(isTemporaryProjectDriveAsset({
    appProperties: { untraced_project_id: "another_project_123456", untraced_asset_type: "scene_image" }
  }, projectId), false);
});


test("cleanup cancels only GitHub runs whose run name contains one of this user's project IDs", () => {
  const ownProject = "project_1234567890123456";
  const otherProject = "project_9876543210987654";
  assert.equal(studioRunMatchesProject({
    display_title: "UNTRACED Render " + ownProject,
    name: "UNTRACED Free Cloud Render"
  }, [ownProject]), true);
  assert.equal(studioRunMatchesProject({
    display_title: "UNTRACED Render " + otherProject,
    name: "UNTRACED Free Cloud Render"
  }, [ownProject]), false);
  assert.equal(studioRunMatchesProject({
    display_title: "UNTRACED Free Cloud Render",
    name: "UNTRACED Free Cloud Render"
  }, [ownProject]), false);
  assert.equal(studioRunMatchesProject({
    display_title: "UNTRACED Render " + ownProject
  }, []), false);
});


test("cleanup includes both raw user ID and namespaced commentary wizard state key", () => {
  assert.deepEqual(cleanupWizardStateKeys("12345"), [
    "12345",
    "commentary-setup:12345",
    "reel-swapper:char:12345",
    "reel-swapper:voice:12345",
    "reel-swapper:setup:12345"
  ]);
});

test("cleanup includes orphaned unified Studio registry rows and deduplicates IDs", () => {
  const ids = collectCleanupProjectIds(
    [{ project_id: "story_1" }, { project_id: "story_2" }],
    [{ project_id: "news_1" }],
    [{ project_id: "reel_1" }],
    [{ project_id: "story_1" }, { project_id: "orphan_registry_1" }]
  );
  assert.deepEqual(ids, ["story_1", "story_2", "news_1", "reel_1", "orphan_registry_1"]);
});
