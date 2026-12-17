import test from "node:test";
import assert from "node:assert/strict";
import { buildSceneRetryInstruction, parseJson, pcmToWav, scriptExcerptForScenes, splitForSpeech, cleanSpeakableNarration, buildFlowManifest, buildAnimaticTimeline, estimateSceneCount, allocateSceneTimings, mapWithConcurrency, normalizeSceneBatch, selectNextImageBatch, selectNextScenePromptBatch, buildSceneCheckpointUpdate, buildSceneCharacterContext, buildImageQcResumeWorkflowId, buildImageQcBatchWorkflowId, extractScriptScenes, minimumNarrationDurationSeconds, buildNarrationTtsPrompt, parseTtsRetryDelayMs, buildCharacterDialogueTtsPrompt, buildCharacterDialogueTurns, buildPendingMithiDialogueCheckpoint, extractSpokenDialogueText, buildNarrationOnlyScript, isDialogueExplicitlyInApprovedScript, characterBibleOutputBudget, validateCharacterBible } from "../src/production.js";

test("parses Gemini TTS retry-after hints from provider messages and headers", () => {
  assert.equal(parseTtsRetryDelayMs("Too Many Requests: retry after 48"), 48_000);
  assert.equal(parseTtsRetryDelayMs("retry after 2m"), 120_000);
  assert.equal(parseTtsRetryDelayMs("4.5s"), 4_500);
  assert.equal(parseTtsRetryDelayMs(""), 30_000);
});

test("sets a conservative minimum duration to catch severely truncated narration", () => {
  assert.equal(minimumNarrationDurationSeconds("one two three four"), 1.5);
  assert.ok(Math.abs(minimumNarrationDurationSeconds(Array(240).fill("word").join(" ")) - 43.2) < 1e-9);
  assert.throws(() => minimumNarrationDurationSeconds("words", 0), /must be positive/);
});

test("selects the first missing scene as a single durable prompt checkpoint", () => {
  const scenes = [
    { scene: 1, image_prompt: "saved 1" },
    { scene: 2, image_prompt: "saved 2" },
    { scene: 4, image_prompt: "saved 4" },
    { scene: 5, image_prompt: "saved 5" }
  ];
  assert.deepEqual(selectNextScenePromptBatch(scenes, 80), { start: 3, end: 3 });
  assert.deepEqual(selectNextScenePromptBatch(scenes, 80, 8), { start: 3, end: 3 });
  assert.equal(selectNextScenePromptBatch([...scenes, { scene: 3, image_prompt: "saved 3" }], 5), null);
});

test("normalizes model scene-number drift using requested ordered batch positions", () => {
  const normalized = normalizeSceneBatch({
    scenes: [
      { scene: 1, image_prompt: "A clear cinematic frame." },
      { scene: 1, narration_beat: "The second beat.", image_prompt: "A second clear frame." }
    ]
  }, 45, 46, "The first approved sentence. The second approved sentence.", 48);
  assert.deepEqual(normalized.scenes.map((scene) => scene.scene), [45, 46]);
  assert.equal(normalized.scenes[0].narration_beat, scriptExcerptForScenes("The first approved sentence. The second approved sentence.", 45, 45, 48));
  assert.equal(normalized.scenes[1].narration_beat, "The second beat.");
});

test("narrator-only scene normalization removes all character and dialogue overlays", () => {
  const normalized = normalizeSceneBatch({
    scenes: [{
      scene: 1,
      image_prompt: "A documentary view of ancient underground tunnels.",
      characters: ["CHAR_01"],
      dialogues: [{ speaker_id: "CHAR_01", text: "An invented line." }]
    }]
  }, 1, 1, "The underground city was discovered in 1963.", 1, null, true);
  assert.deepEqual(normalized.scenes[0].characters, []);
  assert.deepEqual(normalized.scenes[0].dialogues, []);
});

test("rejects an individual scene with no usable image prompt", () => {
  assert.throws(() => normalizeSceneBatch({ scenes: [{ scene: 45, narration_beat: "A beat." }] }, 45, 45, "A beat.", 48),
    /Scene 45 is missing a valid image prompt/);
});

test("builds a bounded corrective instruction after invalid scene JSON", () => {
  const instruction = buildSceneRetryInstruction(new Error("AI returned malformed scene batch JSON."), 2, 3);
  assert.match(instruction, /attempt 2\/3/);
  assert.match(instruction, /malformed scene batch JSON/);
  assert.match(instruction, /Output JSON only/);
  assert.match(instruction, /non-empty image_prompt/);
  assert.ok(instruction.length < 1200);
});

test("allocates a larger bounded response budget for long character bibles", () => {
  assert.ok(characterBibleOutputBudget("short story") >= 4096);
  assert.ok(characterBibleOutputBudget(Array(5000).fill("word").join(" ")) > 4096);
  assert.equal(characterBibleOutputBudget(Array(20000).fill("word").join(" ")), 8192);
});

test("validates a complete unique character bible and rejects broken cast entries", () => {
  const bible = {
    visual_style: "Hand-drawn 2D anime",
    characters: [{ id: "CHAR_01", name: "Asha" }, { id: "CHAR_02", name: "Dev" }],
    locations: [{ id: "LOC_01", name: "Gurukul" }]
  };
  assert.equal(validateCharacterBible(bible), bible);
  const narratorOnly = { visual_style: "Documentary", characters: [], locations: [] };
  assert.equal(validateCharacterBible(narratorOnly, { allowEmptyCharacters: true }), narratorOnly);
  assert.throws(() => validateCharacterBible(narratorOnly), /characters and locations arrays/);
  assert.throws(() => validateCharacterBible({ ...bible, characters: [{ id: "CHAR_01", name: "Asha" }, { id: "CHAR_01", name: "Dev" }] }), /duplicate character IDs/);
  assert.throws(() => validateCharacterBible({ ...bible, characters: [{ id: "", name: "Asha" }] }), /requires a non-empty id and name/);
  assert.throws(() => validateCharacterBible({ ...bible, locations: [{}] }), /location 1 requires/);
});

test("parses plain and fenced JSON model responses", () => {
  assert.deepEqual(parseJson('{"ok":true}', "test"), { ok: true });
  assert.deepEqual(parseJson('```json\n{"ok":true}\n```', "test"), { ok: true });
});

test("extracts one balanced JSON object when the model adds surrounding prose", () => {
  assert.deepEqual(parseJson('Here is the result:\n{"scenes":[{"scene":19,"image_prompt":"door {old}"}]}\nDone.', "test"),
    { scenes: [{ scene: 19, image_prompt: "door {old}" }] });
});

test("rejects malformed JSON instead of saving an invalid production pack", () => {
  assert.throws(() => parseJson("not json", "test"), /invalid test JSON/);
  assert.throws(() => parseJson('{"broken":}', "test"), /malformed test JSON/);
});

test("splits narration into bounded chunks without dropping text", () => {
  const source = ("A sentence. ").repeat(30);
  const chunks = splitForSpeech(source, 80);
  assert.ok(chunks.length > 1);
  assert.ok(chunks.every((chunk) => chunk.length <= 80));
  assert.equal(chunks.join(" "), source.trim());
});

test("wraps PCM narration bytes in a valid mono 16-bit WAV header", () => {
  const pcm = new Uint8Array([1, 2, 3, 4]);
  const wav = pcmToWav(pcm, 24000, 1, 16);
  assert.equal(wav.length, 48);
  assert.equal(new TextDecoder().decode(wav.slice(0, 4)), "RIFF");
  assert.equal(new TextDecoder().decode(wav.slice(8, 12)), "WAVE");
  assert.equal(new DataView(wav.buffer).getUint32(24, true), 24000);
  assert.equal(new DataView(wav.buffer).getUint32(40, true), 4);
});

 
test("uses only the relevant narration excerpt for a scene batch", () => {
  const script = Array.from({ length: 70 }, (_, i) => `Sentence ${i + 1}.`).join(" ");
  const excerpt = scriptExcerptForScenes(script, 21, 22, 70);
  assert.match(excerpt, /Sentence 21\./);
  assert.match(excerpt, /Sentence 22\./);
  assert.doesNotMatch(excerpt, /Sentence 1\./);
  assert.doesNotMatch(excerpt, /Sentence 70\./);
});

test("builds a Flow manifest with fixed character IDs and per-scene mappings", () => {
  const project = {
    project_id: "story-001",
    topic: "Haunted mansion",
    voice: { duration_seconds: 20 },
    production: {
      character_bible: {
        visual_style: "cinematic 2D anime illustration",
        global_negative_prompt: "different face, inconsistent clothes",
        characters: [{ id: "CHAR_01", name: "Emma", face_and_hair: "long black hair" }]
      },
      scenes: [
        { scene: 2, characters: ["CHAR_01"], image_prompt: "Emma opens the door.", negative_prompt: "blurry" },
        { scene: 1, characters: ["CHAR_01"], image_prompt: "Emma enters the hall." }
      ]
    }
  };
  const manifest = buildFlowManifest(project);
  assert.equal(manifest.scenes.length, 2);
  assert.equal(manifest.scenes[0].filename, "scene_001.png");
  assert.deepEqual(manifest.scenes[0].characters, ["CHAR_01"]);
  assert.match(manifest.scenes[0].prompt, /cinematic 2D anime illustration/);
  assert.equal(manifest.scenes[1].negative_prompt, "different face, inconsistent clothes, blurry");
  assert.equal(manifest.audio_duration_seconds, 20);
  assert.equal(manifest.scenes[0].start_seconds, 0);
  assert.equal(manifest.scenes[1].end_seconds, 20);
});


test("builds a Flow manifest for narrator-only documentary projects without inventing visible characters", () => {
  const manifest = buildFlowManifest({
    project_id: "documentary-001",
    topic: "An ancient underwater city",
    voice: { duration_seconds: 24 },
    production: {
      character_bible: {
        visual_style: "cinematic historically grounded documentary imagery",
        global_negative_prompt: "cartoon people, presenter, mascot",
        characters: [],
        locations: [{ id: "LOC_01", name: "Underwater archaeological site" }]
      },
      scenes: [
        { scene: 1, image_prompt: "A wide underwater archaeological landscape.", characters: [], dialogues: [] },
        { scene: 2, image_prompt: "Stone structures covered in marine growth.", characters: [], dialogues: [] }
      ]
    }
  });
  assert.equal(manifest.scenes.length, 2);
  assert.deepEqual(manifest.character_bible.characters, []);
  assert.deepEqual(manifest.scenes[0].characters, []);
  assert.match(manifest.scenes[0].prompt, /historically grounded documentary imagery/);
  assert.equal(manifest.scenes[1].end_seconds, 24);
});

test("still rejects a truly missing or incomplete Character Bible", () => {
  assert.throws(() => buildFlowManifest({
    project_id: "missing-bible",
    production: { scenes: [{ scene: 1, image_prompt: "A clear scene." }] }
  }), /character bible is missing or incomplete/i);
});

test("builds a studio animatic timeline with separate visual, narration, dialogue and sound tracks", () => {
  const manifest = buildFlowManifest({
    project_id: "animatic-001",
    topic: "A lost letter",
    voice: { duration_seconds: 18 },
    production: {
      character_bible: {
        visual_style: "2D anime",
        global_negative_prompt: "blur",
        characters: [{ id: "HERO", name: "Hero" }]
      },
      scenes: [
        {
          scene: 1, image_prompt: "Hero finds a letter.",
          narration_beat: "A letter lies under the door.",
          shot_type: "close-up", camera_movement: "slow push-in",
          character_action: "Hero reaches down.",
          location: "old hallway", transition: "cut",
          dialogues: [{ speaker_id: "HERO", speaker_name: "Hero", text: "What is this?", emotion: "curious" }],
          soundscape: { ambience: "rain", sound_effects: [{ cue: "paper rustle", timing: "mid-scene", intensity: "subtle" }], music_mood: "mystery" }
        },
        { scene: 2, image_prompt: "Hero opens the letter.", narration_beat: "He opens it." }
      ]
    }
  });
  const animatic = buildAnimaticTimeline(manifest);
  assert.equal(animatic.status, "ready");
  assert.equal(animatic.rendered_preview, false);
  assert.equal(animatic.scene_count, 2);
  assert.equal(animatic.tracks.visual[0].shot_type, "close-up");
  assert.equal(animatic.tracks.visual[0].camera_movement, "slow push-in");
  assert.equal(animatic.tracks.narration.length, 2);
  assert.equal(animatic.tracks.dialogue[0].speaker_id, "HERO");
  assert.equal(animatic.tracks.dialogue[0].timing_source, "scene_interval_estimate_pending_phoneme_alignment");
  assert.equal(animatic.tracks.sound[0].sound_effects[0].cue, "paper rustle");
  assert.equal(animatic.runtime_seconds, 18);
});


test("animatic falls back to deterministic seven-second scene timing without narration alignment", () => {
  const animatic = buildAnimaticTimeline({
    project_id: "animatic-no-voice",
    topic: "Silent sequence",
    audio_timing_source: "not_available",
    audio_duration_seconds: null,
    scenes: [
      { scene: 1, narration_beat: "First beat." },
      { scene: 2, narration_beat: "Second beat." }
    ]
  });
  assert.equal(animatic.tracks.visual[0].start_seconds, 0);
  assert.equal(animatic.tracks.visual[0].end_seconds, 7);
  assert.equal(animatic.tracks.visual[1].start_seconds, 7);
  assert.equal(animatic.runtime_seconds, 14);
  assert.equal(animatic.timing_source, "estimated_scene_pacing_7s");
});

test("rejects animatic timelines with invalid scene timing", () => {
  assert.throws(() => buildAnimaticTimeline({
    scenes: [{ scene: 1, start_seconds: 2, end_seconds: 1, duration_seconds: 0 }]
  }), /invalid timing/);
});


test('estimates scene count from narration runtime at a 7-second visual pace', () => {
  // 135 words/minute: 945 words is exactly 7 minutes, or 60 seven-second scenes.
  assert.equal(estimateSceneCount(Array(945).fill('word').join(' ')), 60);
  assert.equal(estimateSceneCount(Array(1540).fill('word').join(' ')), 98);
  assert.equal(estimateSceneCount(Array(1540).fill('word').join(' '), 7, 135, 420), 60);
  assert.equal(estimateSceneCount(Array(1540).fill('word').join(' '), 7, 135, 490), 70);
  assert.equal(estimateSceneCount('one two three four five', 2, 150), 1);
  assert.throws(() => estimateSceneCount('words', 0), /positive numbers/);
});

test('allocates narration-weighted intervals that cover exact audio duration', () => {
  const timed = allocateSceneTimings([{ scene: 1, narration_beat: 'short beat' }, { scene: 2, narration_beat: 'a much longer narration beat with more words' }], 30);
  assert.equal(timed[0].start_seconds, 0);
  assert.equal(timed[1].end_seconds, 30);
  assert.ok(timed[1].duration_seconds > timed[0].duration_seconds);
  assert.equal(timed.reduce((sum, scene) => sum + scene.duration_seconds, 0), 30);
});

test("mapWithConcurrency respects the configured worker limit and preserves result order", async () => {
  let active = 0;
  let maximumActive = 0;
  const results = await mapWithConcurrency([1, 2, 3, 4, 5, 6], 2, async (value) => {
    active += 1;
    maximumActive = Math.max(maximumActive, active);
    await new Promise((resolve) => setTimeout(resolve, 2));
    active -= 1;
    return value * 10;
  });
  assert.equal(maximumActive, 2);
  assert.deepEqual(results, [10, 20, 30, 40, 50, 60]);
});

test("mapWithConcurrency waits for active workers and surfaces a batch error", async () => {
  let finished = 0;
  await assert.rejects(
    mapWithConcurrency([1, 2, 3, 4], 2, async (value) => {
      await new Promise((resolve) => setTimeout(resolve, 2));
      finished += 1;
      if (value === 2) throw new Error("batch failed");
      return value;
    }),
    /batch failed/
  );
  assert.ok(finished >= 2 && finished <= 3, `expected active workers to settle without processing the entire queue; got ${finished}`);
});


test("selects only the next bounded set of missing images and preserves saved checkpoints", () => {
  const scenes = [
    { scene: 4, drive_file_id: "drive-4", qc: { status: "passed", review_mode: "vision_ai" } },
    { scene: 3 },
    { scene: 1, drive_file_id: "drive-1", qc: { status: "passed", review_mode: "vision_ai" } },
    { scene: 2 },
    { scene: 5 },
    { scene: 6 }
  ];
  assert.deepEqual(selectNextImageBatch(scenes, 1).map((scene) => scene.scene), [2]);
  assert.deepEqual(selectNextImageBatch(scenes, 2).map((scene) => scene.scene), [2, 3]);
  assert.deepEqual(selectNextImageBatch(scenes, 3).map((scene) => scene.scene), [2, 3, 5]);
  assert.deepEqual(selectNextImageBatch(scenes, 2).filter((scene) => scene.drive_file_id && scene.qc?.status === "passed"), []);
});


test("requeues only missing or structurally unvalidated image checkpoints", () => {
  const scenes = [
    { scene: 1, image_file_id: "legacy-telegram-file" },
    { scene: 2, drive_file_id: "structural-only-drive-file", qc: { status: "passed", review_mode: "structural_only" } },
    { scene: 3, drive_file_id: "vision-approved-drive-file", qc: { status: "passed", review_mode: "vision_ai" } },
    { scene: 4, drive_file_id: "unreviewed-drive-file", qc: { status: "rejected" } }
  ];
  assert.deepEqual(selectNextImageBatch(scenes, 3).map((scene) => scene.scene), [1, 4]);
});

test("does not regenerate saved deferred-QC background plates; selects the next missing scene", () => {
  const scenes = [
    { scene: 1, drive_file_id: "background-1", qc: { status: "deferred", review_mode: "structural_only" }, image_role: "background_only" },
    { scene: 2, drive_file_id: "background-2", qc: { status: "deferred", review_mode: "structural_only" }, image_role: "background_only" },
    { scene: 3 },
    { scene: 4 }
  ];
  assert.deepEqual(selectNextImageBatch(scenes, 1).map((scene) => scene.scene), [3]);
  assert.deepEqual(selectNextImageBatch(scenes, 2).map((scene) => scene.scene), [3, 4]);
});


test("image QC workflow IDs are checkpoint-scoped and distinct from original image-generation IDs", () => {
  const projectId = "20261205T075421Z-5-friend-12th-class-8a356529";
  const firstCheckpoint = "2026-12-06T00:00:00.000Z";
  const secondCheckpoint = "2026-12-06T00:15:00.000Z";
  const resume = buildImageQcResumeWorkflowId(projectId, firstCheckpoint);
  const nextBatch = buildImageQcBatchWorkflowId(projectId, 2, firstCheckpoint);
  assert.match(resume, /^image-qc-resume-/);
  assert.match(nextBatch, /^image-qc-batch-/);
  assert.notEqual(nextBatch, "image-batch-" + projectId + "-2");
  assert.notEqual(buildImageQcResumeWorkflowId(projectId, secondCheckpoint), resume);
  assert.notEqual(buildImageQcBatchWorkflowId(projectId, 2, secondCheckpoint), nextBatch);
});

test("image QC workflow ID helpers reject invalid checkpoints", () => {
  assert.throws(() => buildImageQcResumeWorkflowId("project", "not-a-date"), /valid project ID and saved checkpoint/);
  assert.throws(() => buildImageQcBatchWorkflowId("project", 0, "2026-12-06T00:00:00.000Z"), /valid project ID, scene number and saved checkpoint/);
});


test("splits long narration into the requested short visual beats", () => {
  const script = "The ancient city was hidden beneath the ground for centuries. " +
    "Researchers later discovered its tunnels, ventilation shafts, water stores and stone doors. " +
    "The underground settlement connected many levels and protected thousands of people.";
  const beats = extractScriptScenes(script, 8);
  assert.equal(beats.length, 8);
  assert.equal(beats.map((beat) => beat.text).join(" "), script);
  assert.ok(beats.every((beat) => beat.text.trim().length > 0));
});

test("extracts explicit screenplay scene headings into durable independent scene beats", () => {
  const script = "SCENE 1 - EXT. OLD HOUSE - NIGHT\nEmma approaches the gate. Rain falls around her.\n\nSCENE 2 - INT. ROOM 309 - NIGHT\nThe door opens by itself. Emma steps inside.";
  const scenes = extractScriptScenes(script, 20);
  assert.equal(scenes.length, 2);
  assert.equal(scenes[0].heading, "SCENE 1 - EXT. OLD HOUSE - NIGHT");
  assert.match(scenes[0].text, /Emma approaches the gate/);
  assert.match(scenes[1].text, /door opens by itself/);
  assert.ok(scenes.every((scene) => scene.extraction_method === "explicit_screenplay_headings"));
});

test("extracts Hindi scene headings without calling a provider", () => {
  const scenes = extractScriptScenes("दृश्य 1: रात का समय\nरीना घर के बाहर खड़ी है।\n\nदृश्य 2: अंदर\nदरवाजा अपने आप खुलता है।", 10);
  assert.equal(scenes.length, 2);
  assert.match(scenes[1].text, /दरवाजा/);
});

test("falls back to sentence-safe narration beats and preserves every sentence once", () => {
  const script = "One begins. Two follows. Three arrives. Four closes.";
  const scenes = extractScriptScenes(script, 2);
  assert.equal(scenes.length, 2);
  assert.equal(scenes.map((scene) => scene.text).join(" "), script);
  assert.ok(scenes.every((scene) => scene.extraction_method === "deterministic_narration_beats"));
});

test("rejects an empty approved script during extraction", () => {
  assert.throws(() => extractScriptScenes("   ", 5), /script is empty/);
});


test("builds compact per-scene character context and keeps exact identity details for mentioned characters", () => {
  const context = buildSceneCharacterContext({
    visual_style: "cinematic 2D anime",
    global_negative_prompt: "no text",
    characters: [
      { id: "CHAR_01", name: "Emma", age_range: "young adult", face_and_hair: "oval face, long black hair", body_and_posture: "slim", fixed_costume: "blue coat", distinctive_details: "silver pendant", voice_profile: { voice_id: "VOICE_01" } },
      { id: "CHAR_02", name: "Maya", face_and_hair: "short brown hair", fixed_costume: "red jacket", voice_profile: { voice_id: "VOICE_02" } }
    ],
    locations: [{ id: "LOC_01", name: "Old House", fixed_visual_details: "rain-dark stone walls" }]
  }, "Emma enters the old house.");
  assert.deepEqual(context.characters.map((character) => character.id), ["CHAR_01"]);
  assert.equal(context.characters[0].fixed_costume, "blue coat");
  assert.equal(context.characters[0].distinctive_details, "silver pendant");
  assert.equal("voice_profile" in context.characters[0], false);
  assert.equal(context.locations[0].name, "Old House");
});

test("uses compact identity summaries when a narration beat does not name a character", () => {
  const context = buildSceneCharacterContext({
    characters: [
      { id: "CHAR_01", name: "Emma", face_and_hair: "long black hair ".repeat(20), fixed_costume: "blue coat ".repeat(20) },
      { id: "CHAR_02", name: "Maya", face_and_hair: "short brown hair", fixed_costume: "red jacket" }
    ]
  }, "The door slowly opens by itself.");
  assert.equal(context.characters.length, 2);
  assert.ok(context.characters[0].face_and_hair.length <= 100);
  assert.ok(context.characters[0].fixed_costume.length <= 100);
});


test("builds an atomic JSON path for one scene without replacing sibling checkpoints", () => {
  const project = {
    status: "images_generating",
    images: { status: "generating", generated: 1, total: 4 },
    production: { scenes: [{ scene: 1 }, { scene: 2 }, { scene: 3 }, { scene: 4 }] }
  };
  const scene = { scene: 3, drive_file_id: "drive-3", qc: { status: "passed", review_mode: "vision_ai" } };
  const checkpoint = buildSceneCheckpointUpdate(project, scene);
  assert.equal(checkpoint.scene_path, "$.production.scenes[2]");
  assert.equal(checkpoint.scene_json, JSON.stringify(scene));
  assert.equal(checkpoint.status, "images_generating");
  assert.equal(checkpoint.images_json, JSON.stringify(project.images));
  assert.throws(() => buildSceneCheckpointUpdate(project, { scene: 8 }), /scene_missing/);
});

test("TTS prompts require a slower, clear and natural pace for narration and character dialogue", () => {
  const narration = buildNarrationTtsPrompt("Hindi", "धीरे बोलो।");
  assert.match(narration, /0\.9x normal conversation/);
  assert.match(narration, /Apply emotion to the meaning of each sentence/);
  assert.match(narration, /brief natural pauses after strong hooks/);
  assert.match(narration, /Do not add channel names, studio names, brand slogans/);
  assert.match(narration, /never speak the words UNTRACED or UNTRACED AI Studio/);
  assert.match(narration, /Do not rush, swallow endings, flatten syllables/);
  assert.match(narration, /Do not add, omit, paraphrase or reorder any other spoken words/);

  const marathi = buildNarrationTtsPrompt("Marathi", "पण पुढे जे घडलं, ते अनपेक्षित होतं.");
  assert.match(marathi, /natural Maharashtra Marathi pronunciation/);
  assert.match(marathi, /do not drift into Hindi pronunciation/);
  assert.match(marathi, /curious lines should sound genuinely inquisitive/);

  const dialogue = buildCharacterDialogueTtsPrompt("Hindi", {
    style: "afraid emotion, whispering",
    text: "कौन है वहाँ?"
  });
  assert.match(dialogue, /0\.85x normal speed/);
  assert.match(dialogue, /articulate every word clearly/);
  assert.match(dialogue, /Keep the character voice identity stable/);
  assert.match(dialogue, /कौन है वहाँ\?/);

});


test("dialogue TTS speaks only dialogue text, excluding speaker labels and stage directions", () => {
  const project = {
    production: {
      character_bible: { characters: [{ id: "CHAR_01", name: "Asha" }] },
      scenes: [{ scene: 1, dialogues: [
        { speaker_id: "CHAR_01", speaker_name: "Asha", text: "Asha: [whispers] The door is open.", emotion: "fear", delivery: "whispering" },
        { speaker_id: "CHAR_01", text: "[gasps] (angrily) Run now!" },
        { speaker_id: "CHAR_01", text: "[looks around] (pause) " }
      ] }]
    }
  };
  const turns = buildCharacterDialogueTurns(project, "Kore");
  assert.equal(turns.length, 2);
  assert.equal(turns[0].text, "The door is open.");
  assert.equal(turns[1].text, "Run now!");
  assert.doesNotMatch(turns.map((turn) => turn.text).join(" "), /Asha:|whispers|gasps|angrily|looks around|pause/);
});

test("queues character dialogue for free Mithi CPU synthesis without a Gemini TTS request", () => {
  const project = {
    script: { language: "Marathi" },
    production: {
      character_bible: { characters: [{ id: "CHAR_01", name: "Asha", voice_profile: { perceived_gender: "feminine" } }] },
      scenes: [{ scene: 1, dialogues: [{ speaker_id: "CHAR_01", speaker_name: "Asha", text: "दार उघड!" }] }]
    }
  };
  const checkpoint = buildPendingMithiDialogueCheckpoint(project, "Kore", "2026-12-13T00:00:00.000Z");
  assert.equal(checkpoint.status, "pending_cpu_tts");
  assert.equal(checkpoint.provider, "Mithi v1 Edge");
  assert.equal(checkpoint.model_id, "Oomni/mithi-v1-edge");
  assert.equal(checkpoint.turns, 1);
  assert.equal(checkpoint.language, "Marathi");
  assert.equal(checkpoint.queued_at, "2026-12-13T00:00:00.000Z");
  assert.equal(buildPendingMithiDialogueCheckpoint({ ...project, production: { scenes: [] } }), null);
});

test("dialogue text extractor preserves ordinary parenthetical spoken wording", () => {
  assert.equal(extractSpokenDialogueText({ text: "I thought (for a moment) this was safe." }), "I thought (for a moment) this was safe.");
});


test("narration TTS removes narrator labels and all bracketed production directions", () => {
  const source = "निवेदक: ही खरी गोष्ट आहे.\n[गंभीर संगीत सुरू]\n(हळू आवाजात) तो दरवाजा उघडतो.\nNarrator: Nobody was there.\n{pause 2 seconds} पण अचानक आवाज आला.";
  const clean = cleanSpeakableNarration(source);
  assert.equal(clean, "ही खरी गोष्ट आहे.\nतो दरवाजा उघडतो.\nNobody was there.\nपण अचानक आवाज आला.");
  assert.doesNotMatch(clean, /निवेदक|Narrator|गंभीर संगीत|हळू आवाजात|pause|\[|\(|\{/i);
});

test("narration TTS preserves spoken words and punctuation when no production cues exist", () => {
  const source = "आजची गोष्ट एका छोट्या गावातून सुरू होते. पण पुढे जे घडले, ते कुणालाच अपेक्षित नव्हते!";
  assert.equal(cleanSpeakableNarration(source), source);
});


test("character dialogue must exist in the approved script and is excluded from narrator TTS", () => {
  const project = {
    files: { "scripts/narration.txt": "Asha: कुठे चाललास?\nतो म्हणाला, मी संध्याकाळी परत येईन." },
    production: { scenes: [{ scene: 1, dialogues: [
      { speaker_id: "CHAR_01", speaker_name: "Asha", text: "कुठे चाललास?" },
      { speaker_id: "CHAR_02", speaker_name: "Dev", text: "मी तुझी वाट पाहत होतो." }
    ] }] }
  };
  assert.equal(isDialogueExplicitlyInApprovedScript(project.files["scripts/narration.txt"], project.production.scenes[0].dialogues[0]), true);
  assert.equal(isDialogueExplicitlyInApprovedScript(project.files["scripts/narration.txt"], project.production.scenes[0].dialogues[1]), false);
  assert.equal(buildNarrationOnlyScript(project), "तो म्हणाला, मी संध्याकाळी परत येईन.");
});

test("scene storyboard rejects invented dialogue not present in the approved script", () => {
  const normalized = normalizeSceneBatch({
    scenes: [{
      image_prompt: "Asha waits at the station.",
      dialogues: [
        { speaker_id: "CHAR_01", speaker_name: "Asha", text: "मी इथेच थांबेन." },
        { speaker_id: "CHAR_02", speaker_name: "Dev", text: "मी परत येईन." }
      ]
    }]
  }, 1, 1, "Asha: मी इथेच थांबेन.", 1);
  assert.deepEqual(normalized.scenes[0].dialogues.map((line) => line.text), ["मी इथेच थांबेन."]);
});
