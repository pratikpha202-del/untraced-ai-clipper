import test from "node:test";
import assert from "node:assert/strict";
import { isApprovedYoutubeAutoPublishReady } from "../src/youtube_publishing.js";

function approvedProject() {
  return {
    status: "metadata_approved",
    metadata: {
      status: "approved",
      platforms: {
        youtube_shorts: { status: "approved" },
        youtube_long: { status: "approved" },
        instagram_reels: { status: "approved" },
        facebook_reels: { status: "approved" },
        facebook_feed: { status: "approved" }
      }
    },
    render: {
      status: "approved",
      approval_scope: "entire_package",
      variants: {
        "9:16": { drive_file_id: "private-shorts-file" },
        "16:9": { drive_file_id: "private-long-file" }
      }
    }
  };
}

test("auto-publish accepts an already-approved project with existing private Drive assets", () => {
  const project = approvedProject();
  assert.equal(project.render.repair_completed_at, undefined);
  assert.equal(isApprovedYoutubeAutoPublishReady(project), true);
});

test("auto-publish still requires all five metadata packs to be approved", () => {
  const project = approvedProject();
  project.metadata.platforms.facebook_feed.status = "pending";
  assert.equal(isApprovedYoutubeAutoPublishReady(project), false);
});

test("auto-publish requires entire-package video approval and both YouTube Drive assets", () => {
  const missingShorts = approvedProject();
  delete missingShorts.render.variants["9:16"].drive_file_id;
  assert.equal(isApprovedYoutubeAutoPublishReady(missingShorts), false);

  const wrongScope = approvedProject();
  wrongScope.render.approval_scope = "preview_only";
  assert.equal(isApprovedYoutubeAutoPublishReady(wrongScope), false);
});
