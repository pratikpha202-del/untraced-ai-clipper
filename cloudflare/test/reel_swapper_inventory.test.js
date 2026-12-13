import test from "node:test";
import assert from "node:assert/strict";
import { summarizeCharacterAssetInventory } from "../src/reel_swapper.js";

test("CHAR_PRATIK inventory counts unique rig parts and preserves reference/manifest separately", () => {
  const summary = summarizeCharacterAssetInventory([
    { name: "UNTRACED_reel-swapper-master_CHAR_PRATIK_reference.jpg", appProperties: {
      untraced_character_id: "CHAR_PRATIK", untraced_asset_type: "reference"
    } },
    { name: "UNTRACED_master_CHAR_PRATIK_rig_part_head.png", appProperties: {
      untraced_character_id: "CHAR_PRATIK", untraced_asset_type: "rig_part", untraced_asset_name: "head"
    } },
    { name: "UNTRACED_master_CHAR_PRATIK_rig_part_body.png", appProperties: {
      untraced_character_id: "CHAR_PRATIK", untraced_asset_type: "rig_part", untraced_asset_name: "body"
    } },
    { name: "UNTRACED_master_CHAR_PRATIK_manifest.json", appProperties: {
      untraced_character_id: "CHAR_PRATIK", untraced_asset_type: "manifest"
    } },
    { name: "UNTRACED_master_CHAR_RUTUJA_rig_part_head.png", appProperties: {
      untraced_character_id: "CHAR_RUTUJA", untraced_asset_type: "rig_part", untraced_asset_name: "head"
    } }
  ]);
  assert.equal(summary.referenceCount, 1);
  assert.equal(summary.manifestCount, 1);
  assert.equal(summary.rigPartFileCount, 2);
  assert.equal(summary.uniqueRigPartCount, 2);
  assert.deepEqual(summary.rigParts.map((part) => part.name).sort(), ["body", "head"]);
  assert.deepEqual(summary.duplicatePartNames, []);
});

test("CHAR_PRATIK inventory flags duplicate rig-part labels without treating them as extra unique parts", () => {
  const summary = summarizeCharacterAssetInventory([
    { name: "head-a.png", appProperties: { untraced_character_id: "CHAR_PRATIK", untraced_asset_type: "rig_part", untraced_asset_name: "head" } },
    { name: "head-b.png", appProperties: { untraced_character_id: "CHAR_PRATIK", untraced_asset_type: "rig_part", untraced_asset_name: "head" } }
  ]);
  assert.equal(summary.rigPartFileCount, 2);
  assert.equal(summary.uniqueRigPartCount, 1);
  assert.deepEqual(summary.duplicatePartNames, ["head"]);
});

test("CHAR_PRATIK inventory safely returns empty summary for missing or unrelated assets", () => {
  const summary = summarizeCharacterAssetInventory([
    { name: "UNTRACED_other_character_reference.jpg", appProperties: { untraced_character_id: "OTHER", untraced_asset_type: "reference" } }
  ]);
  assert.equal(summary.matchedFileCount, 0);
  assert.equal(summary.uniqueRigPartCount, 0);
  assert.equal(summary.referenceCount, 0);
});
