import test from "node:test";
import assert from "node:assert/strict";
import { generateProductionPack } from "../src/production.js";

function mockEnv() {
  const writes = [];
  return {
    writes,
    DB: {
      prepare(sql) {
        return {
          bind(...values) {
            return { async run() { writes.push({ sql, values }); return { success: true }; } };
          }
        };
      }
    }
  };
}

test("Scene Agent refuses to run without a persisted Character Bible", async () => {
  const env = mockEnv();
  const project = {
    project_id: "generic-project",
    topic: "generic story",
    files: { "scripts/narration.txt": "A short story begins. The friends walk home together. They discover a hidden garden and decide to explore it before the evening ends." },
    production: { scenes: [] }
  };
  await assert.rejects(
    generateProductionPack(env, project, async () => {}, { stage: "scenes", sceneRange: { start: 1, end: 1 } }),
    /requires the saved Character Agent bible checkpoint/
  );
  assert.equal(env.writes.length, 0);
});

test("Scene Agent can independently consume a saved Character Bible and reuse scene checkpoints", async () => {
  const env = mockEnv();
  const bible = {
    visual_style: "consistent hand-drawn 2D anime",
    global_negative_prompt: "no text",
    characters: [{ id: "CHAR_01", name: "Asha" }],
    locations: []
  };
  const scenes = [
    { scene: 1, narration_beat: "A short story begins. The friends walk home together.", image_prompt: "Asha opens the door." },
    { scene: 2, narration_beat: "They discover a hidden garden and decide to explore it before the evening ends.", image_prompt: "Friends explore a hidden garden." }
  ];
  const project = {
    project_id: "generic-project",
    topic: "generic story",
    voice: { duration_seconds: 14 },
    files: { "scripts/narration.txt": "A short story begins. The friends walk home together. They discover a hidden garden and decide to explore it before the evening ends." },
    production: { character_bible: bible, scenes, scene_count: 2, target_scene_count: 2 }
  };
  const updated = await generateProductionPack(env, project, async () => {
    throw new Error("No scene prompt generation should be needed for saved checkpoints.");
  }, { stage: "scenes", sceneRange: { start: 1, end: 1 } });
  assert.equal(updated.status, "production_pack_ready");
  assert.equal(updated.production.character_bible, bible);
  assert.equal(updated.production.scene_status, "ready");
  assert.equal(updated.production.scenes.length, 2);
  assert.equal(updated.production.scene_extraction.status, "ready");
  assert.equal(env.writes.length, 1, "only the provider-independent scene extraction checkpoint should be written; saved prompts are reused");
});

test("production pack rejects unsupported specialist stage names", async () => {
  await assert.rejects(
    generateProductionPack({}, { files: { "scripts/narration.txt": "A story." } }, async () => {}, { stage: "publish" }),
    /Unknown production-pack stage/
  );
});


test("parallel scene workers can defer project writes until their merged group checkpoint", async () => {
  const env = mockEnv();
  const project = {
    project_id: "generic-project",
    topic: "generic story",
    voice: { duration_seconds: 14 },
    files: { "scripts/narration.txt": "A short story begins. The friends walk home together. They discover a hidden garden and decide to explore it before the evening ends." },
    production: {
      character_bible: {
        visual_style: "consistent hand-drawn 2D anime",
        global_negative_prompt: "no text",
        characters: [{ id: "CHAR_01", name: "Asha" }],
        locations: []
      },
      scenes: [
        { scene: 1, narration_beat: "A short story begins. The friends walk home together.", image_prompt: "Asha opens the door." },
        { scene: 2, narration_beat: "They discover a hidden garden and decide to explore it before the evening ends.", image_prompt: "Friends explore a hidden garden." }
      ],
      scene_count: 2,
      target_scene_count: 2
    }
  };
  const updated = await generateProductionPack(env, project, async () => {}, {
    stage: "scenes",
    sceneRange: { start: 1, end: 1 },
    persistSceneCheckpoint: false
  });
  assert.equal(updated.production.scene_count, 2);
  assert.equal(updated.production.scene_status, "ready");
  assert.equal(env.writes.length, 0, "parallel workers must not overwrite each other's project_json before the merged checkpoint");
});
