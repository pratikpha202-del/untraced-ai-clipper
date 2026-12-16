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
        instagram_reels: { status: "pending" },
        facebook_reels: { status: "pending" },
        facebook_feed: { status: "pending" }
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

test("YouTube auto-publish does not require Instagram or Facebook approval", () => {
  assert.equal(isApprovedYoutubeAutoPublishReady(approvedProject()), true);
});

test("YouTube auto-publish still requires every selected YouTube metadata pack", () => {
  const project = approvedProject();
  project.metadata.platforms.youtube_long.status = "pending";
  assert.equal(isApprovedYoutubeAutoPublishReady(project), false);
});

test("YouTube auto-publish requires the matching approved video asset", () => {
  const missingShorts = approvedProject();
  delete missingShorts.render.variants["9:16"].drive_file_id;
  assert.equal(isApprovedYoutubeAutoPublishReady(missingShorts), false);

  const missingLong = approvedProject();
  delete missingLong.render.variants["16:9"].drive_file_id;
  assert.equal(isApprovedYoutubeAutoPublishReady(missingLong), false);
});

test("YouTube long-form projects need only their selected YouTube destination", () => {
  const project = approvedProject();
  project.metadata.platforms = {
    youtube_long: { status: "approved" },
    instagram_reels: { status: "pending" },
    facebook_reels: { status: "pending" },
    facebook_feed: { status: "pending" }
  };
  delete project.render.variants["9:16"];
  assert.equal(isApprovedYoutubeAutoPublishReady(project), true);
});


test("long-form story selects YouTube Long even if stale Shorts metadata exists", () => {
  const project = approvedProject();
  project.content_mode = "story_long_form";
  project.output_profile = { kind: "youtube_long_video", required_aspects: ["16:9"] };
  project.metadata.platforms.youtube_shorts.status = "pending";
  delete project.render.variants["9:16"];
  assert.equal(isApprovedYoutubeAutoPublishReady(project), true);
});

test("auto-publish still requires entire-package video approval", () => {
  const project = approvedProject();
  project.render.approval_scope = "preview_only";
  assert.equal(isApprovedYoutubeAutoPublishReady(project), false);
});
