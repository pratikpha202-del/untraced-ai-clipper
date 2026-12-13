import test from "node:test";
import assert from "node:assert/strict";
import { buildCharacterDialogueTurns, buildFlowManifest, geminiTtsRetryDelayMs, getDialoguePauseSeconds, normalizeSceneBatch } from "./production.js";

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


test("builds stable distinct character voices and emotion-aware dialogue turns", () => {
  const turns = buildCharacterDialogueTurns({
    script: { language: "Hindi" },
    production: {
      character_bible: {
        characters: [
          { id: "CHAR_01", name: "Asha", voice_profile: { gemini_voice_name: "Kore", pitch: "mid", timbre: "warm", accent: "Indian Hindi", speaking_style: "gentle" } },
          { id: "CHAR_02", name: "Ravi", voice_profile: { gemini_voice_name: "Kore", pitch: "low", timbre: "rough", accent: "Indian Hindi", speaking_style: "measured" } }
        ]
      },
      scenes: [
        { scene: 2, dialogues: [{ speaker_id: "CHAR_02", speaker_name: "Ravi", text: "कौन है वहाँ?", emotion: "afraid", delivery: "whisper urgently" }] },
        { scene: 1, dialogues: [{ speaker_id: "CHAR_01", speaker_name: "Asha", text: "मुझे कुछ सुनाई दिया।", emotion: "nervous", delivery: "quiet and hesitant" }] }
      ]
    }
  }, "Kore");
  assert.equal(turns.length, 2);
  assert.deepEqual(turns.map((turn) => turn.scene), [1, 2]);
  assert.equal(turns[0].voice_name, "Puck");
  assert.equal(turns[1].voice_name, "Charon");
  assert.match(turns[1].style, /afraid emotion/);
  assert.match(turns[1].style, /whisper urgently/);
  assert.equal(turns[1].speaker_id, "CHAR_02");
});

test("rejects dialogue whose speaker is not in the locked character bible", () => {
  assert.throws(() => buildCharacterDialogueTurns({
    production: {
      character_bible: { characters: [{ id: "CHAR_01", name: "Asha" }] },
      scenes: [{ scene: 1, dialogues: [{ speaker_id: "UNKNOWN", text: "Hello" }] }]
    }
  }), /unknown character speaker_id/);
});

test("returns no character dialogue track when scenes contain no dialogue", () => {
  assert.deepEqual(buildCharacterDialogueTurns({
    production: { character_bible: { characters: [{ id: "CHAR_01", name: "Asha" }] }, scenes: [{ scene: 1, dialogues: [] }] }
  }), []);
});

test("dialogue pauses default to half a second and grow for scene/emotional beats", () => {
  assert.equal(getDialoguePauseSeconds({ scene: 1, text: "Hello.", emotion: "neutral" }, { scene: 1 }), 0.5);
  assert.equal(getDialoguePauseSeconds({ scene: 1, text: "Are you sure?", emotion: "neutral" }, { scene: 1 }), 0.7);
  assert.equal(getDialoguePauseSeconds({ scene: 1, text: "I heard something…", emotion: "afraid" }, { scene: 1 }), 0.9);
  assert.equal(getDialoguePauseSeconds({ scene: 1, text: "Wait.", emotion: "neutral" }, { scene: 2 }), 0.75);
  assert.equal(getDialoguePauseSeconds({ scene: 1, text: "No!", emotion: "shocked" }, { scene: 2 }), 0.85);
});


test("reuses one stable voice for every dialogue line from the same character", () => {
  const dialogueLines = Array.from({ length: 24 }, (_, index) => ({
    speaker_id: "CHAR_01",
    speaker_name: "Asha",
    text: "Dialogue line " + String(index + 1)
  }));
  const turns = buildCharacterDialogueTurns({
    production: {
      character_bible: {
        characters: [{ id: "CHAR_01", name: "Asha", voice_profile: { gemini_voice_name: "Kore" } }]
      },
      scenes: [
        { scene: 1, dialogues: dialogueLines.slice(0, 12) },
        { scene: 2, dialogues: dialogueLines.slice(12) }
      ]
    }
  }, "Kore");
  assert.equal(turns.length, 24);
  assert.equal(new Set(turns.map((turn) => turn.voice_name)).size, 1);
  assert.ok(turns.every((turn) => turn.voice_name === "Puck"));
});

test("assigns a distinct stable voice to each character, not each line", () => {
  const turns = buildCharacterDialogueTurns({
    production: {
      character_bible: {
        characters: [
          { id: "CHAR_01", name: "Asha", voice_profile: { gemini_voice_name: "Kore" } },
          { id: "CHAR_02", name: "Ravi", voice_profile: { gemini_voice_name: "Kore" } }
        ]
      },
      scenes: [{
        scene: 1,
        dialogues: [
          { speaker_id: "CHAR_01", text: "Asha one." },
          { speaker_id: "CHAR_02", text: "Ravi one." },
          { speaker_id: "CHAR_01", text: "Asha two." },
          { speaker_id: "CHAR_02", text: "Ravi two." }
        ]
      }]
    }
  }, "Kore");
  assert.equal(turns[0].voice_name, turns[2].voice_name);
  assert.equal(turns[1].voice_name, turns[3].voice_name);
  assert.notEqual(turns[0].voice_name, turns[1].voice_name);
});

test("reuses stable prebuilt voices instead of failing when the cast exceeds the voice pool", () => {
  const characters = Array.from({ length: 10 }, (_, index) => ({
    id: "CHAR_" + String(index + 1).padStart(2, "0"),
    name: "Character " + String(index + 1),
    voice_profile: { gemini_voice_name: "Kore" }
  }));
  const dialogues = characters.map((character) => ({
    speaker_id: character.id,
    speaker_name: character.name,
    text: "First line from " + character.name
  }));
  dialogues.push(...characters.map((character) => ({
    speaker_id: character.id,
    speaker_name: character.name,
    text: "Second line from " + character.name
  })));
  const turns = buildCharacterDialogueTurns({
    production: {
      character_bible: { characters },
      scenes: [{ scene: 1, dialogues }]
    }
  }, "Kore");
  assert.equal(turns.length, 20);
  for (const character of characters) {
    const ownTurns = turns.filter((turn) => turn.speaker_id === character.id);
    assert.equal(ownTurns.length, 2);
    assert.equal(ownTurns[0].voice_name, ownTurns[1].voice_name);
    assert.notEqual(ownTurns[0].voice_name, "Kore");
  }
});

test("Gemini TTS retry delay respects provider retry hints and rate-limit backoff", () => {
  assert.equal(geminiTtsRetryDelayMs(200, "", "", 0), 0);
  assert.equal(geminiTtsRetryDelayMs(429, "", "", 0), 15000);
  assert.equal(geminiTtsRetryDelayMs(503, "", "", 2), 60000);
  assert.equal(geminiTtsRetryDelayMs(429, "12", "", 0), 12000);
  assert.equal(geminiTtsRetryDelayMs(429, "", "24s", 0), 24000);
});
