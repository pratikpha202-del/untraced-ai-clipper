import test from "node:test";
import assert from "node:assert/strict";
import { allocateSceneTimingsFromWordTimestamps, buildFlowManifest } from "../src/production.js";

test("maps each scene narration beat to exact forced-alignment word boundaries", () => {
  const timed = allocateSceneTimingsFromWordTimestamps([
    { scene: 1, narration_beat: "The door opens." },
    { scene: 2, narration_beat: "Emma turns back." }
  ], [
    { word: "The", start: 0.1, end: 0.25 },
    { word: "door", start: 0.26, end: 0.55 },
    { word: "opens.", start: 0.56, end: 0.9 },
    { word: "Emma", start: 1.2, end: 1.5 },
    { word: "turns", start: 1.51, end: 1.8 },
    { word: "back.", start: 1.81, end: 2.1 }
  ], 2.5);

  assert.equal(timed[0].start_seconds, 0.1);
  assert.equal(timed[0].end_seconds, 0.9);
  assert.equal(timed[1].start_seconds, 1.2);
  assert.equal(timed[1].end_seconds, 2.1);
  assert.equal(timed[0].timing_source, "word_level_forced_alignment");
});

test("fails closed when narration cannot be matched to aligned audio words", () => {
  assert.throws(() => allocateSceneTimingsFromWordTimestamps([
    { scene: 1, narration_beat: "The locked door opens." }
  ], [
    { word: "A", start: 0, end: 0.1 },
    { word: "door", start: 0.11, end: 0.3 },
    { word: "opens", start: 0.31, end: 0.6 }
  ], 1), /could not be matched/);
});

test("rejects overlapping or invalid word timestamps", () => {
  assert.throws(() => allocateSceneTimingsFromWordTimestamps([
    { scene: 1, narration_beat: "Hello world." }
  ], [
    { word: "Hello", start: 0.2, end: 0.5 },
    { word: "world", start: 0.4, end: 0.7 }
  ], 1), /chronological and non-overlapping/);
});

test("accepts a silent scene only with an explicit ordered interval", () => {
  const timed = allocateSceneTimingsFromWordTimestamps([
    { scene: 1, narration_beat: "Wait here." },
    { scene: 2, narration_required: false, start_seconds: 0.8, end_seconds: 1.1 },
    { scene: 3, narration_beat: "Run now." }
  ], [
    { word: "Wait", start: 0.1, end: 0.3 },
    { word: "here.", start: 0.31, end: 0.6 },
    { word: "Run", start: 1.2, end: 1.4 },
    { word: "now.", start: 1.41, end: 1.7 }
  ], 2);

  assert.equal(timed[1].timing_source, "authored_silent_interval");
  assert.equal(timed[1].duration_seconds, 0.3);
  assert.equal(timed[2].start_seconds, 1.2);
});


test("production manifest prefers forced-aligned word timestamps over weighted estimates", () => {
  const manifest = buildFlowManifest({
    project_id: "audio-aligned-story",
    topic: "A quiet hallway",
    voice: {
      duration_seconds: 2.5,
      word_timestamps: [
        { word: "The", start: 0.1, end: 0.25 },
        { word: "door", start: 0.26, end: 0.55 },
        { word: "opens.", start: 0.56, end: 0.9 },
        { word: "Emma", start: 1.2, end: 1.5 },
        { word: "turns", start: 1.51, end: 1.8 },
        { word: "back.", start: 1.81, end: 2.1 }
      ]
    },
    production: {
      character_bible: { visual_style: "2D anime", characters: [{ id: "emma" }] },
      scenes: [
        { scene: 1, image_prompt: "Door opens", narration_beat: "The door opens." },
        { scene: 2, image_prompt: "Emma turns", narration_beat: "Emma turns back." }
      ]
    }
  });
  assert.equal(manifest.audio_timing_source, "word_level_forced_alignment");
  assert.equal(manifest.scenes[0].start_seconds, 0.1);
  assert.equal(manifest.scenes[1].end_seconds, 2.1);
});

test("production manifest labels weighted timing as an estimate when alignment is absent", () => {
  const manifest = buildFlowManifest({
    project_id: "audio-estimated-story",
    topic: "A quiet hallway",
    voice: { duration_seconds: 2.5 },
    production: {
      character_bible: { visual_style: "2D anime", characters: [{ id: "emma" }] },
      scenes: [{ scene: 1, image_prompt: "Door opens", narration_beat: "The door opens." }]
    }
  });
  assert.equal(manifest.audio_timing_source, "estimated_narration_weighted");
  assert.equal(manifest.scenes[0].timing_source, "estimated_narration_weighted");
});


test("word alignment normalizes Unicode punctuation without losing accented words", () => {
  const timed = allocateSceneTimingsFromWordTimestamps([
    { scene: 1, narration_beat: "Café, door!" }
  ], [
    { word: "Café", start: 0.1, end: 0.3 },
    { word: "door!", start: 0.31, end: 0.6 }
  ], 1);
  assert.equal(timed[0].start_seconds, 0.1);
  assert.equal(timed[0].end_seconds, 0.6);
});
