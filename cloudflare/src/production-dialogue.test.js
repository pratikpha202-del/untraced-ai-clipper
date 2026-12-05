import test from "node:test";
import assert from "node:assert/strict";
import { buildFlowManifest, normalizeSceneBatch } from "./production.js";

test("scene normalization keeps dialogue assigned to locked character IDs", () => {
  const result = normalizeSceneBatch({
    scenes: [{
      scene: 99,
      narration_beat: "The friends arrive at the station.",
      narration_required: false,
      characters: ["CHAR_01", "CHAR_02"],
      dialogues: [
        { speaker_id: "CHAR_02", speaker_name: "Rutuja", text: "Are we there?", emotion: "curious", lip_sync_required: true }
      ],
      soundscape: {
        ambience: "busy railway platform",
        sound_effects: [{ cue: "train brakes", timing: "before reply", intensity: "medium" }],
        music_mood: "warm anticipation",
        music_start: "after dialogue",
        music_end: "fade at scene end",
        silence_beats: ["brief pause before answer"]
      },
      image_prompt: "Two characters at a railway platform.",
      negative_prompt: "no text"
    }]
  }, 4, 4, "Approved story excerpt.", 8);
  const scene = result.scenes[0];
  assert.equal(scene.scene, 4);
  assert.equal(scene.narration_required, false);
  assert.equal(scene.dialogues[0].speaker_id, "CHAR_02");
  assert.equal(scene.dialogues[0].text, "Are we there?");
  assert.equal(scene.dialogues[0].lip_sync_required, true);
  assert.equal(scene.soundscape.ambience, "busy railway platform");
  assert.equal(scene.soundscape.sound_effects[0].cue, "train brakes");
});

test("scene normalization rejects dialogue without a speaker identity", () => {
  assert.throws(() => normalizeSceneBatch({
    scenes: [{
      narration_beat: "A scene.",
      image_prompt: "A cinematic scene.",
      dialogues: [{ text: "Hello" }]
    }]
  }, 1, 1, "A scene.", 1), /speaker_id and non-empty text/);
});

test("flow manifest retains scene dialogue and unique soundscape", () => {
  const manifest = buildFlowManifest({
    project_id: "audio-test",
    topic: "A short story",
    production: {
      character_bible: {
        visual_style: "2D anime",
        global_negative_prompt: "no artifacts",
        characters: [{
          id: "CHAR_01", name: "Asha",
          voice_profile: {
            voice_id: "VOICE_CHAR_01",
            perceived_gender: "feminine",
            pitch: "mid",
            timbre: "warm",
            gemini_voice_name: "Kore"
          }
        }]
      },
      scenes: [{
        scene: 1,
        image_prompt: "Asha enters a room.",
        characters: ["CHAR_01"],
        narration_beat: "Asha entered the room.",
        narration_required: false,
        dialogues: [{ speaker_id: "CHAR_01", speaker_name: "Asha", text: "Hello." }],
        soundscape: { ambience: "quiet room", sound_effects: [], music_mood: "none" }
      }]
    }
  });
  assert.equal(manifest.scenes[0].narration_required, false);
  assert.equal(manifest.scenes[0].dialogues[0].speaker_id, "CHAR_01");
  assert.equal(manifest.scenes[0].soundscape.ambience, "quiet room");
});
