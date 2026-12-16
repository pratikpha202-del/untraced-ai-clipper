import test from "node:test";
import assert from "node:assert/strict";
import { generateProductionPack, buildStoryProductionBlueprint } from "../src/production.js";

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


test("Story Blueprint supports narrator-only documentary scripts without inventing a cast", () => {
  const blueprint = buildStoryProductionBlueprint({
    topic: "Derinkuyu underground city",
    script: "An underground city was discovered beneath Cappadocia.",
    sceneExtraction: {
      status: "ready",
      scenes: [{ scene: 1, heading: "Discovery", text: "An underground city was discovered beneath Cappadocia." }]
    },
    characterBible: { characters: [] }
  });
  assert.equal(blueprint.narrator_only, true);
  assert.equal(blueprint.content_mode, "documentary");
  assert.equal(blueprint.character_count, 0);
  assert.deepEqual(blueprint.characters, []);
  assert.equal(blueprint.production_order.includes("character_references_and_rigs"), false);
  assert.equal(blueprint.gates.character_references_require_blueprint, false);
});

test("Story Blueprint freezes script-derived scene and character counts before production", () => {
  const blueprint = buildStoryProductionBlueprint({
    topic: "The Missing Letter",
    script: "Cast: Asha, Dev, Kaka. Asha finds a letter. Kaka arrives.",
    sceneExtraction: {
      status: "ready",
      scenes: [
        { scene: 1, heading: "The Letter", text: "Asha finds an old letter while Dev waits nearby." },
        { scene: 2, heading: "The Visitor", text: "Kaka arrives at the old house and speaks to Asha." }
      ]
    },
    characterBible: {
      characters: [
        { id: "CHAR_01", name: "Asha", role: "lead", age_range: "young adult" },
        { id: "CHAR_02", name: "Dev", role: "friend" },
        { id: "CHAR_03", name: "Kaka", role: "supporting" }
      ]
    }
  });
  assert.equal(blueprint.status, "ready");
  assert.equal(blueprint.scene_count, 2);
  assert.equal(blueprint.character_count, 3);
  assert.deepEqual(blueprint.scenes[0].character_ids, ["CHAR_01", "CHAR_02"]);
  assert.deepEqual(blueprint.scenes[1].character_ids, ["CHAR_01", "CHAR_03"]);
  assert.equal(blueprint.scenes[1].character_mapping, "explicit_name_mention");
  assert.equal(blueprint.gates.scene_prompt_authoring_requires_character_references, true);
  assert.equal(blueprint.gates.slideshow_fallback_allowed, false);
  assert.equal(blueprint.gates.paid_provider_fallback_allowed, false);
});

test("Story Blueprint rejects missing cast, incomplete extraction and duplicate identities", () => {
  const base = {
    script: "An approved story.",
    sceneExtraction: { status: "ready", scenes: [{ scene: 1, heading: "Opening", text: "The opening beat." }] },
    characterBible: { characters: [{ id: "CHAR_01", name: "Asha" }] }
  };
  assert.throws(() => buildStoryProductionBlueprint({ ...base, characterBible: {} }), /valid Character Agent checkpoint/);
  assert.throws(() => buildStoryProductionBlueprint({ ...base, sceneExtraction: { status: "pending", scenes: [] } }), /ready, non-empty scene extraction/);
  assert.throws(() => buildStoryProductionBlueprint({
    ...base,
    characterBible: { characters: [{ id: "CHAR_01", name: "Asha" }, { id: "CHAR_01", name: "Dev" }] }
  }), /duplicate character/);
});

test("Story Blueprint never guesses a character's scene placement from an unrelated scene", () => {
  const blueprint = buildStoryProductionBlueprint({
    script: "Approved story.",
    sceneExtraction: { status: "ready", scenes: [{ scene: 1, text: "An empty corridor at midnight." }] },
    characterBible: { characters: [{ id: "CHAR_01", name: "Asha" }] }
  });
  assert.deepEqual(blueprint.scenes[0].character_ids, []);
  assert.equal(blueprint.scenes[0].character_mapping, "not_explicitly_resolved");
});
