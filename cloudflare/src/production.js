import { generateWithFallback } from "./ai.js";
import { recordUsage } from "./usage.js";

export async function claimScenePrompt(db, projectId, sceneNumber, claimToken, leaseMs = 15 * 60 * 1000) {
  const scene = Number(sceneNumber);
  if (!db || !projectId || !Number.isInteger(scene) || scene < 1 || !claimToken) {
    throw new Error("A valid project, scene number, database and unique claim token are required.");
  }
  const now = new Date();
  const nowIso = now.toISOString();
  const leaseUntil = new Date(now.getTime() + Math.max(60_000, Number(leaseMs) || 0)).toISOString();
  await db.prepare(`INSERT INTO scene_prompt_claims
    (project_id, scene_number, claim_token, status, lease_expires_at, updated_at)
    VALUES (?, ?, ?, 'claimed', ?, ?)
    ON CONFLICT(project_id, scene_number) DO UPDATE SET
      claim_token = excluded.claim_token,
      status = 'claimed',
      lease_expires_at = excluded.lease_expires_at,
      updated_at = excluded.updated_at
    WHERE scene_prompt_claims.status != 'completed'
      AND (scene_prompt_claims.claim_token = excluded.claim_token
        OR COALESCE(julianday(scene_prompt_claims.lease_expires_at), 0) <= julianday(?))`)
    .bind(String(projectId), scene, String(claimToken), leaseUntil, nowIso, nowIso).run();
  const row = await db.prepare("SELECT claim_token, status FROM scene_prompt_claims WHERE project_id = ? AND scene_number = ?")
    .bind(String(projectId), scene).first();
  return row?.status === "claimed" && row?.claim_token === String(claimToken);
}

export async function completeScenePromptClaim(db, projectId, sceneNumber, claimToken) {
  const result = await db.prepare(`UPDATE scene_prompt_claims
    SET status = 'completed', lease_expires_at = '9999-12-31T23:59:59.999Z', updated_at = ?
    WHERE project_id = ? AND scene_number = ? AND claim_token = ?`)
    .bind(new Date().toISOString(), String(projectId), Number(sceneNumber), String(claimToken)).run();
  return Number(result?.meta?.changes ?? result?.changes ?? 0) > 0;
}

export async function releaseScenePromptClaim(db, projectId, sceneNumber, claimToken) {
  await db.prepare(`UPDATE scene_prompt_claims
    SET status = 'pending', lease_expires_at = '1970-01-01T00:00:00.000Z', updated_at = ?
    WHERE project_id = ? AND scene_number = ? AND claim_token = ? AND status = 'claimed'`)
    .bind(new Date().toISOString(), String(projectId), Number(sceneNumber), String(claimToken)).run();
}

export function buildImageQcResumeWorkflowId(projectId, checkpointUpdatedAt) {
  const checkpoint = Date.parse(String(checkpointUpdatedAt || ""));
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(String(projectId || "")) || !Number.isFinite(checkpoint)) {
    throw new Error("Image QC resume requires a valid project ID and saved checkpoint timestamp.");
  }
  return "image-qc-resume-" + projectId + "-" + checkpoint;
}

export function buildImageQcBatchWorkflowId(projectId, nextScene, checkpointUpdatedAt) {
  const checkpoint = Date.parse(String(checkpointUpdatedAt || ""));
  const scene = Number(nextScene);
  if (!/^[A-Za-z0-9_-]{16,100}$/.test(String(projectId || "")) || !Number.isInteger(scene) || scene < 1 || !Number.isFinite(checkpoint)) {
    throw new Error("Image QC continuation requires a valid project ID, scene number and saved checkpoint timestamp.");
  }
  return "image-qc-batch-" + projectId + "-" + scene + "-" + checkpoint;
}

function extractJsonObject(source) {
  const text = String(source || "").trim().replace(/^\uFEFF/, "");
  const candidates = [];
  const fenced = text.match(new RegExp("\\x60{3}(?:json)?\\s*([\\s\\S]*?)\\s*\\x60{3}", "i"));
  if (fenced) candidates.push(fenced[1]);
  candidates.push(text);
  for (const candidate of candidates) {
    const first = candidate.indexOf("{");
    if (first < 0) continue;
    let depth = 0;
    let inString = false;
    let escaped = false;
    for (let i = first; i < candidate.length; i += 1) {
      const ch = candidate[i];
      if (inString) {
        if (escaped) escaped = false;
        else if (ch === "\\") escaped = true;
        else if (ch === '"') inString = false;
        continue;
      }
      if (ch === '"') inString = true;
      else if (ch === "{") depth += 1;
      else if (ch === "}") {
        depth -= 1;
        if (depth === 0) return candidate.slice(first, i + 1);
      }
    }
  }
  return null;
}

export async function mapWithConcurrency(items, concurrency, mapper) {
  const values = Array.from(items || []);
  if (!values.length) return [];
  const limit = Math.max(1, Math.min(values.length, Math.floor(Number(concurrency) || 1)));
  const results = new Array(values.length);
  let cursor = 0;
  let firstError = null;

  const worker = async () => {
    while (!firstError) {
      const index = cursor++;
      if (index >= values.length) return;
      try {
        results[index] = await mapper(values[index], index);
      } catch (error) {
        firstError = error;
      }
    }
  };

  await Promise.all(Array.from({ length: limit }, () => worker()));
  if (firstError) throw firstError;
  return results;
}

export function parseJson(text, label) {
  const candidate = extractJsonObject(text);
  if (!candidate) throw new Error("AI returned invalid " + label + " JSON.");
  try { return JSON.parse(candidate); }
  catch { throw new Error("AI returned malformed " + label + " JSON."); }
}

export function characterBibleOutputBudget(script) {
  const words = String(script || "").trim().split(/\s+/).filter(Boolean).length;
  return Math.max(4096, Math.min(8192, 4096 + Math.ceil(words / 2)));
}

export function validateCharacterBible(value, { allowEmptyCharacters = false } = {}) {
  if (!value || typeof value !== "object" || Array.isArray(value)
      || typeof value.visual_style !== "string" || !value.visual_style.trim()
      || !Array.isArray(value.characters) || (!allowEmptyCharacters && !value.characters.length)
      || !Array.isArray(value.locations)) {
    throw new Error("Character bible is incomplete; expected visual_style, characters and locations arrays.");
  }
  const ids = new Set();
  const names = new Set();
  for (const [index, character] of value.characters.entries()) {
    if (!character || typeof character !== "object" || Array.isArray(character)
        || typeof character.id !== "string" || !character.id.trim()
        || typeof character.name !== "string" || !character.name.trim()) {
      throw new Error("Character bible character " + (index + 1) + " requires a non-empty id and name.");
    }
    const id = character.id.trim();
    const name = character.name.trim().toLocaleLowerCase();
    if (ids.has(id) || names.has(name)) throw new Error("Character bible contains duplicate character IDs or names.");
    ids.add(id);
    names.add(name);
  }
  for (const [index, location] of value.locations.entries()) {
    if (!location || typeof location !== "object" || Array.isArray(location)
        || typeof location.id !== "string" || !location.id.trim()
        || typeof location.name !== "string" || !location.name.trim()) {
      throw new Error("Character bible location " + (index + 1) + " requires a non-empty id and name.");
    }
  }
  return value;
}

function scriptFor(project) {
  const script = project?.files?.["scripts/narration.txt"];
  if (!script) throw new Error("Approved narration script is missing from this project.");
  return script;
}

// Storyboard pacing target: one visual scene about every 7 seconds at 135 spoken words/minute.
export function estimateSceneCount(script, targetSceneSeconds = 7, wordsPerMinute = 135, audioDurationSeconds = null) {
  const words = String(script || '').trim().split(/\s+/).filter(Boolean).length;
  if (!words) throw new Error('Approved narration script is empty.');
  const sceneSeconds = Number(targetSceneSeconds);
  const pace = Number(wordsPerMinute);
  if (!Number.isFinite(sceneSeconds) || sceneSeconds <= 0 || !Number.isFinite(pace) || pace <= 0) {
    throw new Error('Scene timing and narration pace must be positive numbers.');
  }
  const actualDuration = Number(audioDurationSeconds);
  const audioSeconds = Number.isFinite(actualDuration) && actualDuration > 0 ? actualDuration : words / pace * 60;
  return Math.max(1, Math.min(200, Math.ceil(audioSeconds / sceneSeconds)));
}

export function scriptExcerptForScenes(script, startScene, endScene, totalScenes = estimateSceneCount(script)) {
  const sentences = String(script || '').replace(/\r/g, '').split(/(?<=[.!?।])\s+/).filter(Boolean);
  if (sentences.length <= 1) return String(script || '');
  const start = Math.max(0, Math.floor(((startScene - 1) / totalScenes) * sentences.length));
  const end = Math.min(sentences.length, Math.max(start + 1, Math.ceil((endScene / totalScenes) * sentences.length)));
  return sentences.slice(start, end).join(' ');
}

// Extract approved screenplay structure locally before provider-dependent visual prompting.
// Explicit scene headings are authoritative; otherwise narration is split at sentence boundaries.
export function extractScriptScenes(script, fallbackSceneCount = null) {
  const source = String(script || "").replace(/\r/g, "").trim();
  if (!source) throw new Error("Approved narration script is empty; scenes cannot be extracted.");
  const headingPattern = /^(?:scene\s*#?\s*\d+\b.*|(?:int\.?|ext\.?|interior\b|exterior\b).{0,180}|(?:दृश्य|सीन)\s*#?\s*\d+\b.*)$/i;
  const groups = []; let currentHeading = ""; let currentLines = []; let foundHeading = false;
  const flush = () => { const text = currentLines.join("\n").trim(); if (text) groups.push({ heading: currentHeading, text }); currentLines = []; };
  for (const line of source.split("\n")) {
    const trimmed = line.trim();
    if (trimmed && headingPattern.test(trimmed)) { foundHeading = true; flush(); currentHeading = trimmed; }
    else currentLines.push(line);
  }
  flush();
  if (foundHeading && groups.length) return groups.slice(0, 200).map((group, index) => ({ scene: index + 1, heading: group.heading || ("Scene " + (index + 1)), text: group.text, extraction_method: "explicit_screenplay_headings" }));
  const sentences = source.split(/(?<=[.!?।])\s+/).map((part) => part.trim()).filter(Boolean);
  if (!sentences.length) return [{ scene: 1, heading: "Scene 1", text: source, extraction_method: "single_narration_beat" }];
  const requested = Math.max(1, Math.min(200, Math.floor(Number(fallbackSceneCount) || 1)));
  const fragments = [...sentences];
  const totalWords = sentences.reduce((sum, sentence) => sum + sentence.split(/\s+/).filter(Boolean).length, 0);
  const count = Math.min(requested, totalWords);
  // If a long narration has fewer sentences than the target visual beats,
  // split the longest sentence at word boundaries rather than silently
  // collapsing a six-minute documentary into only a few static scenes.
  while (fragments.length < count) {
    let longestIndex = -1;
    let longestWords = [];
    for (let index = 0; index < fragments.length; index += 1) {
      const words = fragments[index].split(/\s+/).filter(Boolean);
      if (words.length > longestWords.length) {
        longestIndex = index;
        longestWords = words;
      }
    }
    if (longestIndex < 0 || longestWords.length < 2) break;
    const midpoint = Math.ceil(longestWords.length / 2);
    fragments.splice(
      longestIndex,
      1,
      longestWords.slice(0, midpoint).join(" "),
      longestWords.slice(midpoint).join(" ")
    );
  }
  // When there are more sentences than the requested beats, merge the
  // shortest adjacent pair so every original sentence is retained exactly once.
  while (fragments.length > count) {
    let mergeAt = 0;
    let smallestPair = Infinity;
    for (let index = 0; index < fragments.length - 1; index += 1) {
      const pairWords = (fragments[index] + " " + fragments[index + 1]).split(/\s+/).filter(Boolean).length;
      if (pairWords < smallestPair) {
        smallestPair = pairWords;
        mergeAt = index;
      }
    }
    fragments.splice(mergeAt, 2, fragments[mergeAt] + " " + fragments[mergeAt + 1]);
  }
  return fragments.map((text, index) => ({
    scene: index + 1,
    heading: "Narration beat " + (index + 1),
    text,
    extraction_method: "deterministic_narration_beats"
  }));
}
/**
 * Freeze the approved script extraction and cast into one versioned production
 * blueprint before any character reference/rig or scene-prompt work begins.
 * Character/scene membership is only assigned when the script explicitly
 * names the character in that scene; the compiler never invents placements.
 */
export function buildStoryProductionBlueprint({ topic = "", script, sceneExtraction, characterBible }) {
  const source = String(script || "").trim();
  if (!source) throw new Error("Story Blueprint requires the approved script.");
  if (!sceneExtraction || sceneExtraction.status !== "ready" ||
      !Array.isArray(sceneExtraction.scenes) || !sceneExtraction.scenes.length) {
    throw new Error("Story Blueprint requires a ready, non-empty scene extraction checkpoint.");
  }
  const sourceCharacters = characterBible?.characters;
  if (!Array.isArray(sourceCharacters)) {
    throw new Error("Story Blueprint requires a valid Character Agent checkpoint.");
  }
  const seenIds = new Set();
  const seenNames = new Set();
  const characters = sourceCharacters.map((item, index) => {
    const id = String(item?.id || item?.character_id || "").trim();
    const name = String(item?.name || item?.display_name || "").trim();
    if (!id || !name) throw new Error("Story Blueprint character " + (index + 1) + " requires a stable ID and display name.");
    if (seenIds.has(id) || seenNames.has(name.toLocaleLowerCase())) {
      throw new Error("Story Blueprint contains duplicate character IDs or names.");
    }
    seenIds.add(id);
    seenNames.add(name.toLocaleLowerCase());
    return {
      character_id: id,
      display_name: name,
      role: String(item.role || "unspecified"),
      age_range: String(item.age_range || ""),
      identity_lock: true
    };
  });
  const scenes = sceneExtraction.scenes.map((item, index) => {
    const scene = Number(item?.scene ?? index + 1);
    const heading = String(item?.heading || ("Scene " + scene)).trim();
    const narration = String(item?.text || "").trim();
    if (!Number.isInteger(scene) || scene !== index + 1 || !narration) {
      throw new Error("Story Blueprint scene extraction must be complete, ordered and non-empty.");
    }
    const lower = narration.toLocaleLowerCase();
    const characterIds = characters
      .filter((character) => lower.includes(character.display_name.toLocaleLowerCase()))
      .map((character) => character.character_id);
    return {
      scene,
      heading,
      narration_beat: narration,
      character_ids: characterIds,
      character_mapping: characterIds.length ? "explicit_name_mention" : "not_explicitly_resolved"
    };
  });
  return {
    schema_version: 1,
    status: "ready",
    source: "approved_script",
    topic: String(topic || "").trim(),
    created_at: new Date().toISOString(),
    scene_count: scenes.length,
    character_count: characters.length,
    characters,
    narrator_only: characters.length === 0,
    content_mode: characters.length === 0 ? "documentary" : "character_story",
    scenes,
    production_order: [
      "story_extraction",
      ...(characters.length ? ["character_references_and_rigs"] : []),
      "scene_prompt_authoring",
      ...(characters.length ? ["scene_animation"] : []),
      "independent_qc",
      ...(characters.length ? ["character_dialogue_mix"] : ["narration_mastering"]),
      "final_video_render",
      "final_video_audit"
    ],
    gates: {
      character_references_require_blueprint: characters.length > 0,
      scene_prompt_authoring_requires_character_references: characters.length > 0,
      animation_requires_qc_approved_scene_assets: characters.length > 0,
      audio_mix_requires_approved_animation: characters.length > 0,
      final_render_requires_scene_images_and_narration: true,
      documentary_mode_requires_no_character_overlays: characters.length === 0,
      slideshow_fallback_allowed: false,
      documentary_slideshow_primary: characters.length === 0,
      paid_provider_fallback_allowed: false
    }
  };
}

export function allocateSceneTimings(scenes, audioDurationSeconds) {
  if (!Array.isArray(scenes) || !scenes.length) throw new Error('At least one scene is required for timing.');
  const duration = Number(audioDurationSeconds);
  if (!Number.isFinite(duration) || duration <= 0) throw new Error('Audio duration must be a positive number.');
  const weights = scenes.map((scene) => Math.max(1, String(scene.narration_beat || scene.narration_text || scene.image_prompt || '').trim().split(/\s+/).filter(Boolean).length));
  const totalWeight = weights.reduce((sum, weight) => sum + weight, 0);
  let cursor = 0;
  return scenes.map((scene, index) => {
    const start_seconds = cursor;
    const end_seconds = index === scenes.length - 1 ? duration : cursor + duration * weights[index] / totalWeight;
    cursor = end_seconds;
    return { ...scene, start_seconds: Number(start_seconds.toFixed(3)), end_seconds: Number(end_seconds.toFixed(3)), duration_seconds: Number((end_seconds - start_seconds).toFixed(3)), timing_source: "estimated_narration_weighted" };
  });
}

export function selectNextImageBatch(scenes, batchSize = 2) {
  const limit = Math.max(1, Math.min(10, Math.floor(Number(batchSize) || 2)));
  return [...(Array.isArray(scenes) ? scenes : [])]
    .filter((scene) => scene && (!scene.drive_file_id || !["passed", "deferred"].includes(String(scene.qc?.status || ""))))
    .sort((a, b) => Number(a.scene) - Number(b.scene))
    .slice(0, limit);
}

export function buildSceneCheckpointUpdate(project, scene) {
  const scenes = project?.production?.scenes;
  if (!Array.isArray(scenes)) throw new Error("project_scene_checkpoint_manifest_missing");
  const index = scenes.findIndex((item) => Number(item?.scene) === Number(scene?.scene));
  if (index < 0) throw new Error("project_scene_checkpoint_scene_missing:" + String(scene?.scene));
  return {
    scene_path: "$.production.scenes[" + index + "]",
    scene_json: JSON.stringify(scene),
    status: String(project.status || ""),
    images_json: JSON.stringify(project.images || {})
  };
}

export function selectNextScenePromptBatch(scenes, targetSceneCount, batchSize = 1) {
  const target = Math.max(0, Math.floor(Number(targetSceneCount) || 0));
  const limit = Math.max(1, Math.min(1, Math.floor(Number(batchSize) || 1)));
  const saved = new Set((Array.isArray(scenes) ? scenes : [])
    .filter((scene) => scene && scene.image_prompt && Number.isInteger(Number(scene.scene)))
    .map((scene) => Number(scene.scene)));
  let start = 1;
  while (start <= target && saved.has(start)) start += 1;
  if (start > target) return null;
  let end = start;
  while (end < target && end - start + 1 < limit && !saved.has(end + 1)) end += 1;
  return { start, end };
}

// Keep scene prompts small: send full visual details only for characters named
// in this narration beat; otherwise send compact identity summaries for continuity.
export function buildSceneCharacterContext(characterBible, narrationBeat) {
  const bible = characterBible && typeof characterBible === "object" ? characterBible : {};
  const beat = String(narrationBeat || "").toLocaleLowerCase();
  const characters = Array.isArray(bible.characters) ? bible.characters : [];
  const mentioned = characters.filter((character) => {
    const name = String(character?.name || "").trim().toLocaleLowerCase();
    const id = String(character?.id || "").trim().toLocaleLowerCase();
    return (name.length > 1 && beat.includes(name)) || (id.length > 2 && beat.includes(id));
  });
  const selected = mentioned.length ? mentioned : characters;
  return {
    visual_style: String(bible.visual_style || "").slice(0, 260),
    global_negative_prompt: String(bible.global_negative_prompt || "").slice(0, 220),
    characters: selected.map((character) => ({
      id: String(character?.id || ""),
      name: String(character?.name || ""),
      ...(mentioned.length ? {
        age_range: String(character?.age_range || ""),
        face_and_hair: String(character?.face_and_hair || ""),
        body_and_posture: String(character?.body_and_posture || ""),
        fixed_costume: String(character?.fixed_costume || ""),
        distinctive_details: String(character?.distinctive_details || "")
      } : {
        fixed_costume: String(character?.fixed_costume || "").slice(0, 100),
        face_and_hair: String(character?.face_and_hair || "").slice(0, 100)
      })
    })),
    locations: (Array.isArray(bible.locations) ? bible.locations : []).slice(0, 4).map((location) => ({
      id: String(location?.id || ""),
      name: String(location?.name || ""),
      fixed_visual_details: String(location?.fixed_visual_details || "").slice(0, 140)
    }))
  };
}

export function normalizeSceneBatch(candidate, batchStart, batchEnd, script, totalScenes, sceneExtraction = null, narratorOnly = false) {
  const expectedCount = batchEnd - batchStart + 1;
  if (!Array.isArray(candidate?.scenes) || candidate.scenes.length !== expectedCount) {
    throw new Error("Expected exactly " + expectedCount + " scenes.");
  }
  const scenes = candidate.scenes.map((scene, index) => {
    const expected = batchStart + index;
    if (!scene || typeof scene !== "object" || Array.isArray(scene)) {
      throw new Error("Scene " + expected + " is not a valid object.");
    }
    if (typeof scene.image_prompt !== "string" || !scene.image_prompt.trim()) {
      throw new Error("Scene " + expected + " is missing a valid image prompt.");
    }
    const narrationBeat = typeof scene.narration_beat === "string" && scene.narration_beat.trim()
      ? scene.narration_beat.trim()
      : (sceneExtraction?.[expected - 1]?.text || scriptExcerptForScenes(script, expected, expected, totalScenes));
    const dialogues = narratorOnly ? [] : (Array.isArray(scene.dialogues) ? scene.dialogues.map((line, lineIndex) => {
      if (!line || typeof line !== "object" || Array.isArray(line) ||
          typeof line.speaker_id !== "string" || !line.speaker_id.trim() ||
          typeof line.text !== "string" || !line.text.trim()) {
        throw new Error("Scene " + expected + " dialogue " + (lineIndex + 1) + " needs a speaker_id and non-empty text.");
      }
      return {
        speaker_id: line.speaker_id.trim(),
        speaker_name: String(line.speaker_name || line.speaker_id).trim(),
        text: line.text.trim(),
        emotion: String(line.emotion || "neutral").slice(0, 40),
        delivery: String(line.delivery || "natural conversational delivery").slice(0, 160),
        lip_sync_required: line.lip_sync_required !== false
      };
    }) : []);
    const soundscape = scene.soundscape && typeof scene.soundscape === "object"
      ? {
          ambience: String(scene.soundscape.ambience || "natural scene ambience").slice(0, 240),
          sound_effects: Array.isArray(scene.soundscape.sound_effects)
            ? scene.soundscape.sound_effects.filter((cue) => cue && typeof cue.cue === "string")
              .map((cue) => ({ cue: cue.cue.slice(0, 180), timing: String(cue.timing || "scene appropriate").slice(0, 100), intensity: ["subtle", "medium", "strong"].includes(cue.intensity) ? cue.intensity : "subtle" }))
            : [],
          music_mood: String(scene.soundscape.music_mood || "none").slice(0, 160),
          music_start: String(scene.soundscape.music_start || "none").slice(0, 80),
          music_end: String(scene.soundscape.music_end || "none").slice(0, 80),
          silence_beats: Array.isArray(scene.soundscape.silence_beats) ? scene.soundscape.silence_beats.map((beat) => String(beat).slice(0, 100)) : []
        }
      : { ambience: "natural scene ambience", sound_effects: [], music_mood: "none", music_start: "none", music_end: "none", silence_beats: [] };
    // Array position is authoritative: models sometimes repeat or drift scene numbers.
    return {
      ...scene,
      scene: expected,
      narration_beat: narrationBeat,
      narration_required: scene.narration_required !== false,
      characters: narratorOnly ? [] : (Array.isArray(scene.characters) ? scene.characters : []),
      dialogues,
      soundscape
    };
  });
  return { scenes };
}
export function buildSceneRetryInstruction(error, attempt, maxAttempts = 3) {
  const detail = String(error?.message || error || "invalid scene JSON").replace(/\s+/g, " ").slice(0, 280);
  return `
SCENE JSON REPAIR REQUIRED (attempt ${attempt}/${maxAttempts}).
The previous response was rejected: ${detail}
Return a fresh, complete JSON object matching the required {"scenes":[...]} schema.
Do not repeat the malformed response. Output JSON only: no markdown fences, prose, comments, trailing commas, or extra keys outside the schema. Include exactly the requested scene number and a non-empty image_prompt. Ensure every dialogue has speaker_id and text, and all strings are correctly escaped. Keep content concise and grounded only in the approved narration and locked Character Bible.`;
}

export async function generateProductionPack(env, project, onProgress = async () => {}, { stage = "all", sceneRange = null, sceneAttempt = 1, previousSceneError = null, persistSceneCheckpoint = true } = {}) {
  if (!["all", "character", "scenes"].includes(stage)) throw new Error("Unknown production-pack stage: " + stage);
  if (stage === "scenes" && !sceneRange) throw new Error("Scene Agent must run one checkpointed scene range per Durable Workflow step.");
  const script = scriptFor(project);
  const topic = project.topic;
  const estimatedSceneCount = estimateSceneCount(script, 7, 135, project.voice?.duration_seconds);
  const newlyExtractedScenes = extractScriptScenes(script, estimatedSceneCount);
  const savedExtraction = project.production?.scene_extraction;
  let extractedScenes = savedExtraction?.status === "ready" && Array.isArray(savedExtraction.scenes) && savedExtraction.scenes.length === newlyExtractedScenes.length ? savedExtraction.scenes : newlyExtractedScenes;
  let targetSceneCount = extractedScenes.length;
  let sceneExtraction = { status: "ready", source: "approved_script", method: extractedScenes[0]?.extraction_method || "saved_checkpoint", scenes: extractedScenes.map((scene, index) => ({ scene: index + 1, heading: String(scene.heading || ("Scene " + (index + 1))), text: String(scene.text || ""), extraction_method: String(scene.extraction_method || extractedScenes[0]?.extraction_method || "saved_checkpoint") })) };
  let characterBible = project.production?.character_bible || null;
  const scenesByNumber = new Map((project.production?.scenes || [])
    .filter((scene) => Number.isInteger(Number(scene.scene)) && Number(scene.scene) <= targetSceneCount && scene.image_prompt)
    .map((scene) => [Number(scene.scene), scene]));

  const persistProgress = async () => {
    project.production = {
      ...(project.production || {}),
      character_bible: characterBible,
      narrator_only: Array.isArray(characterBible?.characters) && characterBible.characters.length === 0,
      content_mode: Array.isArray(characterBible?.characters) && characterBible.characters.length === 0 ? "documentary" : "character_story",
      scene_extraction: sceneExtraction,
      scenes: [...scenesByNumber.values()].sort((a, b) => a.scene - b.scene),
      scene_count: scenesByNumber.size,
      target_scene_count: targetSceneCount,
      status: "generating"
    };
    project.status = stage === "scenes" ? "scene_generating" : "production_pack_generating";
    project.updated_at = new Date().toISOString();
    if (stage !== "scenes" || persistSceneCheckpoint) {
      await env.DB.prepare("UPDATE projects SET status = ?, updated_at = ?, project_json = ? WHERE project_id = ?")
        .bind(project.status, project.updated_at, JSON.stringify(project), project.project_id).run();
    }
  };

  if (stage === "scenes" && !characterBible) throw new Error("Scene Agent requires the saved Character Agent bible checkpoint.");

  // Save extraction before Character Agent provider calls. Scene Agent already
  // has a durable Character Bible checkpoint and writes only its merged scene checkpoint.
  if (stage !== "scenes") await persistProgress();

  if (!characterBible) {
    let bibleError = null;
    const maxBibleAttempts = 4;
    const outputBudget = characterBibleOutputBudget(script);
    for (let attempt = 1; attempt <= maxBibleAttempts; attempt += 1) {
      await onProgress(attempt === 1
        ? "Preparing character bible and visual style…"
        : `Repairing character bible JSON (attempt ${attempt}/${maxBibleAttempts})…`);
      const retryInstruction = attempt === 1 ? "" : `
PREVIOUS RESPONSE FAILED VALIDATION: ${String(bibleError?.message || "invalid JSON").slice(0, 300)}.
Repair the specific problem and return a complete, compact Character Bible. Preserve all story characters. Output one JSON object only; no markdown fences, comments, trailing commas, or surrounding prose.`;
      try {
        const bibleResult = await generateWithFallback(env,
          `You are a professional 2D animation production designer. Build a concise continuity bible for this approved story. Preserve only details essential for consistent visuals.
TOPIC: ${topic}
APPROVED SCRIPT:
${script}

Return exactly one valid JSON object matching this schema:
{"visual_style":"string","global_negative_prompt":"string","characters":[{"id":"CHAR_01","name":"string","age_range":"string","role":"string","face_and_hair":"string","body_and_posture":"string","fixed_costume":"string","distinctive_details":"string","personality_and_expression":"string","voice_profile":{"voice_id":"VOICE_CHAR_01","perceived_gender":"masculine|feminine|androgynous","age_quality":"...","pitch":"low|mid|high","timbre":"...","accent":"...","speaking_style":"...","emotion_range":["..."],"gemini_voice_name":"Kore"}}],"locations":[{"id":"LOC_01","name":"string","fixed_visual_details":"string"}]}
Requirements: characters may be an empty array. If the approved script is informational, documentary, educational, historical or narrator-led and contains no person who must visibly appear on screen, return characters: [] exactly. Do NOT invent a narrator, host, presenter, mascot, avatar, puppet or background person. The narrator is audio-only. Add a character only when a specific person is explicitly part of the visual action or dialogue in the approved script. For character-led stories, include only recurring or visually important scripted characters and give each a distinct consistent voice_profile. Locations must be an array (it may be empty only if the script has no identifiable location). When characters is empty, define a premium documentary visual style with historically grounded environments, maps, architecture, artifacts and cinematic realistic imagery; no cartoon people or character overlays. When characters are present, lock their face, eyes, hair, skin tone, body proportions, costume and silhouette in a unified premium 2D animation style.
Output rules: JSON only; double quotes for keys and strings; no markdown, comments, trailing commas, NaN or undefined.${retryInstruction}`,
          { maxOutputTokens: outputBudget, jsonMode: true }
        );
        characterBible = validateCharacterBible(parseJson(bibleResult.text, "character bible"), { allowEmptyCharacters: true });
        bibleError = null;
        break;
      } catch (error) {
        bibleError = error;
      }
    }
    if (!characterBible) {
      throw new Error(`Character bible generation failed after 4 JSON-mode attempts: ${bibleError?.message || "unknown validation error"}. Approved script and narration are preserved; retry /produce to continue.`);
    }
  }

  // Documentary mode uses a shorter visual beat target than character stories.
  // Rebuild the extraction only after the Character Agent has decided there is
  // no visible cast; story projects retain their existing seven-second pacing.
  if (Array.isArray(characterBible?.characters) && characterBible.characters.length === 0) {
    const documentaryCount = estimateSceneCount(script, 6, 135, project.voice?.duration_seconds);
    if (documentaryCount !== targetSceneCount) {
      const documentaryScenes = extractScriptScenes(script, documentaryCount);
      extractedScenes = savedExtraction?.status === "ready"
        && Array.isArray(savedExtraction.scenes)
        && savedExtraction.scenes.length === documentaryScenes.length
        ? savedExtraction.scenes
        : documentaryScenes;
      targetSceneCount = extractedScenes.length;
      sceneExtraction = {
        status: "ready",
        source: "approved_script",
        method: extractedScenes[0]?.extraction_method || "deterministic_narration_beats",
        scenes: extractedScenes.map((scene, index) => ({
          scene: index + 1,
          heading: String(scene.heading || ("Narration beat " + (index + 1))),
          text: String(scene.text || ""),
          extraction_method: String(scene.extraction_method || "deterministic_narration_beats")
        }))
      };
      for (const sceneNo of scenesByNumber.keys()) {
        if (sceneNo > targetSceneCount) scenesByNumber.delete(sceneNo);
      }
    }
  }
  await persistProgress();

  if (stage === "character") {
    const storyBlueprint = buildStoryProductionBlueprint({
      topic, script, sceneExtraction, characterBible
    });
    project.production = { ...(project.production || {}), character_bible: characterBible, story_blueprint: storyBlueprint, narrator_only: characterBible.characters.length === 0, content_mode: characterBible.characters.length === 0 ? "documentary" : "character_story", scenes: [...scenesByNumber.values()].sort((a, b) => a.scene - b.scene), scene_count: scenesByNumber.size, target_scene_count: targetSceneCount, character_status: "ready", status: "character_ready" };
    project.status = "character_ready";
    project.updated_at = new Date().toISOString();
    await env.DB.prepare("UPDATE projects SET status = ?, updated_at = ?, project_json = ? WHERE project_id = ?")
      .bind(project.status, project.updated_at, JSON.stringify(project), project.project_id).run();
    return project;
  }

  // One scene per Durable Workflow step keeps each Worker invocation's
  // provider, D1 and progress requests safely bounded. Saved prompts are skipped.
  const narratorOnly = Array.isArray(characterBible?.characters) && characterBible.characters.length === 0;
  const visualModeInstruction = narratorOnly
    ? "NARRATOR-ONLY DOCUMENTARY MODE: show only historically grounded locations, maps, architecture, artifacts, terrain, diagrams and relevant objects. Never show a narrator, host, presenter, avatar, puppet, mascot, human silhouette or invented person."
    : "CHARACTER STORY MODE: show only locked characters explicitly required by this narration beat; preserve their canonical design.";
  const exampleCharacters = narratorOnly ? "[]" : '["CHAR_01"]';
  const exampleDialogues = narratorOnly ? "[]" : '[{"speaker_id":"CHAR_01","speaker_name":"character name","text":"dialogue grounded in the approved story; do not invent plot facts","emotion":"curious|happy|sad|angry|afraid|whispering|neutral","delivery":"natural conversational delivery","lip_sync_required":true}]';
  const imagePromptInstruction = narratorOnly
    ? "Standalone realistic documentary keyframe showing a specific subject from the narration: archival-quality location photography, archaeological architecture, terrain, historical map, cross-section diagram or artifact as appropriate. No people, no characters, no cartoon, no text or logos."
    : "Standalone premium hand-drawn 2D anime film keyframe. Repeat the locked character's exact face, eyes, hair, body proportions and fixed costume; show one clear physical action and readable emotion, cinematic framing, detailed architecture, motivated lighting and depth. No flat vector art, no text or logos.";
  const batchSize = 1;
  const batchConcurrency = 1;
  const sceneGroupSize = 6;
  const sceneGroupCount = Math.ceil(targetSceneCount / sceneGroupSize);
  const batches = [];
  if (sceneRange) {
    const start = Number(sceneRange.start);
    const end = Number(sceneRange.end);
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 1 ||
        end !== start || end > targetSceneCount) {
      throw new Error("Scene Agent checkpoint range must contain exactly one valid scene number.");
    }
    if (!scenesByNumber.has(start)) batches.push({ start, end });
  }

  // Serialize D1 checkpoint writes. Parallel workers only generate in memory;
  // each completed batch is merged into the shared map and persisted atomically
  // before its worker reports completion.
  let checkpointQueue = Promise.resolve();
  await mapWithConcurrency(batches, batchConcurrency, async ({ start: batchStart, end: batchEnd }) => {
    let parsed = null;
    const groupNumber = Math.floor((batchStart - 1) / sceneGroupSize) + 1;
    const groupStart = (groupNumber - 1) * sceneGroupSize + 1;
    const groupEnd = Math.min(targetSceneCount, groupStart + sceneGroupSize - 1);
    await onProgress(`Group ${groupNumber}/${sceneGroupCount} (scenes ${groupStart}-${groupEnd}) • creating scene ${batchStart}/${targetSceneCount}…`);
    const attempt = Math.max(1, Math.min(3, Math.floor(Number(sceneAttempt) || 1)));
    const retryNote = attempt === 1 ? "" : buildSceneRetryInstruction(
      new Error(String(previousSceneError || "The previous scene response failed validation.")),
      attempt,
      3
    );
    await onProgress(attempt === 1
      ? `Generating scene ${batchStart} prompt (durable attempt ${attempt}/3)…`
      : `Repairing scene ${batchStart} JSON (durable attempt ${attempt}/3)…`);
    const result = await generateWithFallback(env,
          `You are a senior storyboard artist. Create exactly ${batchEnd - batchStart + 1} sequential image prompts for scenes ${batchStart} through ${batchEnd} of a ${targetSceneCount}-scene ${narratorOnly ? "informational documentary" : "2D animated story"}. The total is calculated from the approved script length; do not add filler scenes. ${visualModeInstruction}
TOPIC: ${topic}
APPROVED NARRATION EXCERPT FOR SCENES ${batchStart}-${batchEnd} (use this portion as the immediate story beat; preserve overall story continuity):
${extractedScenes.slice(batchStart - 1, batchEnd).map((scene) => scene.text).join("\n\n")}

COMPACT SCENE CHARACTER CONTEXT (preserve these exact identities; only relevant character detail is included):
${JSON.stringify(buildSceneCharacterContext(characterBible, extractedScenes[batchStart - 1]?.text))}

Return ONLY one compact JSON object, with no markdown or explanation:
{"scenes":[{"scene":${batchStart},"narration_beat":"exact narration words represented by this scene","narration_required":true,"characters":${exampleCharacters},"location":"LOC_01","dialogues":${exampleDialogues},"soundscape":{"ambience":"scene-specific environmental bed","sound_effects":[{"cue":"specific event","timing":"when it occurs","intensity":"subtle|medium|strong"}],"music_mood":"scene-specific mood or none","music_start":"scene start|after dialogue|none","music_end":"scene end|fade before dialogue|none","silence_beats":["intentional pauses"]},"image_prompt":"${imagePromptInstruction}","negative_prompt":"..."}]}.
Include exactly ${batchEnd - batchStart + 1} scenes numbered ${batchStart} to ${batchEnd}. Keep the JSON compact: image_prompt 40-50 words, narration_beat at most 30 words, no more than 2 short dialogue lines, sound_effects at most 1 item, silence_beats at most 1 item. Use empty arrays when there is no dialogue or effect. ${narratorOnly ? "Each image_prompt must describe a distinct narration-matched documentary subject, location, map, architectural detail, artifact or diagram with a clear camera angle and motivated lighting." : "Each image_prompt must show one clear physical action, readable emotion, camera angle, key environment detail and motivated lighting."} Avoid repeating long character-bible descriptions; use the compact locked context above. ${narratorOnly ? "Narrator-only documentary: characters and dialogues must remain empty arrays in every scene. Do not add any person or avatar. Visuals must change to match the exact facts in the narration." : "Extract dialogue separately from narration; assign only locked character IDs, preserve the approved story and do not invent plot facts. Give the scene a specific soundscape; dialogue must fit the scene and support lip-sync."} Escape double quotes inside strings. Output the complete JSON object; never stop mid-string or mid-object. Do not add trailing commas.${retryNote}`,
          // Rotate through configured providers for each bounded JSON repair attempt.
          // Never sleep inside this Worker invocation; Durable Workflow owns retries.
          { maxOutputTokens: 2400, jsonMode: true, groqJsonMode: false, maxRetryRounds: 1, maxAutoWaitMs: 0 }
        );
    try {
      const candidate = parseJson(result.text, `scene batch ${batchStart}-${batchEnd}`);
      parsed = normalizeSceneBatch(candidate, batchStart, batchEnd, script, targetSceneCount, extractedScenes, narratorOnly);
    } catch (error) {
      const validationError = new Error(
        "SCENE_VALIDATION: Scene " + batchStart + " prompt failed validation on durable attempt " + attempt + "/3: " +
        String(error?.message || error).slice(0, 500)
      );
      validationError.code = "SCENE_VALIDATION";
      throw validationError;
    }


    checkpointQueue = checkpointQueue.then(async () => {
      for (let i = 0; i < parsed.scenes.length; i += 1) {
        const scene = parsed.scenes[i];
        const expected = batchStart + i;
        scenesByNumber.set(expected, {
          ...scene,
          filename: `scene_${String(expected).padStart(3, "0")}.png`,
          status: "prompt_ready"
        });
      }
      await persistProgress();
      await onProgress(`Visual prompts ready: ${scenesByNumber.size}/${targetSceneCount} (parallel batch ${batchStart}-${batchEnd} saved).`);
    });
    await checkpointQueue;
  });
  await checkpointQueue;
  const allScenesReady = scenesByNumber.size >= targetSceneCount &&
    Array.from({ length: targetSceneCount }, (_, index) => index + 1).every((sceneNo) => scenesByNumber.has(sceneNo));
  project.production = {
    ...(project.production || {}),
    character_bible: characterBible,
    scenes: [...scenesByNumber.values()].sort((a, b) => a.scene - b.scene),
    scene_count: scenesByNumber.size,
    target_scene_count: targetSceneCount,
    character_status: "ready",
    scene_status: allScenesReady ? "ready" : "generating",
    status: allScenesReady ? "ready" : "generating"
  };
  project.status = allScenesReady ? "production_pack_ready" : "scene_generating";
  return project;
}

export function cleanSpeakableNarration(value) {
  let text = String(value || "").replace(/\r/g, "").normalize("NFC");
  // Remove parenthesized, square-bracketed and brace-enclosed production cues,
  // including nested cues, before narration is sent to TTS.
  for (let pass = 0; pass < 4; pass += 1) {
    const previous = text;
    text = text
      .replace(/\[[^\[\]]*\]/gu, " ")
      .replace(/\([^()]*\)/gu, " ")
      .replace(/\{[^{}]*\}/gu, " ");
    if (text === previous) break;
  }
  // Remove narrator/speaker labels when they appear as standalone line prefixes.
  text = text.replace(/^\s*(?:narrator|narration|voice[- ]?over|vo|speaker|निवेदक|निवेदन|सूत्रधार|कथन|वाचक|नरेशन|नॅरेटर)\s*[:：-]\s*/gimu, "");
  // Production headings are not spoken content.
  text = text.replace(/^\s*(?:narration|voice[- ]?over|script|audio|दृश्य|सीन|भाग|प्रस्तावना|समारोप)\s*#?\s*\d*\s*[:：-]?\s*$/gimu, "");
  return text
    .split("\n")
    .map((line) => line.replace(/^\s+|\s+$/gu, ""))
    .filter(Boolean)
    .join("\n")
    .replace(/[ \t]{2,}/gu, " ")
    .replace(/\n{3,}/gu, "\n\n")
    .trim();
}

export function minimumNarrationDurationSeconds(text, maxWordsPerMinute = 240) {
  const words = String(text || "").trim().split(/\s+/).filter(Boolean).length;
  const pace = Number(maxWordsPerMinute);
  if (!Number.isFinite(pace) || pace <= 0) throw new Error("Maximum narration pace must be positive.");
  return Math.max(1.5, words / pace * 60 * 0.72);
}

export function splitForSpeech(text, maxChars = 2200) {
  const sentences = String(text).replace(/\r/g, "").split(/(?<=[.!?।])\s+/).filter(Boolean);
  const chunks = [];
  let current = "";
  for (const sentence of sentences) {
    if (sentence.length > maxChars) {
      if (current) { chunks.push(current); current = ""; }
      for (let i = 0; i < sentence.length; i += maxChars) chunks.push(sentence.slice(i, i + maxChars));
      continue;
    }
    if (current && current.length + sentence.length + 1 > maxChars) {
      chunks.push(current);
      current = sentence;
    } else current += (current ? " " : "") + sentence;
  }
  if (current) chunks.push(current);
  return chunks;
}

export function pcmToWav(pcm, sampleRate = 24000, channels = 1, bitsPerSample = 16) {
  const header = new ArrayBuffer(44);
  const view = new DataView(header);
  const write = (offset, value) => { for (let i = 0; i < value.length; i += 1) view.setUint8(offset + i, value.charCodeAt(i)); };
  write(0, "RIFF"); view.setUint32(4, 36 + pcm.length, true); write(8, "WAVE");
  write(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
  view.setUint16(22, channels, true); view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * channels * bitsPerSample / 8, true);
  view.setUint16(32, channels * bitsPerSample / 8, true); view.setUint16(34, bitsPerSample, true);
  write(36, "data"); view.setUint32(40, pcm.length, true);
  const output = new Uint8Array(44 + pcm.length);
  output.set(new Uint8Array(header), 0); output.set(pcm, 44);
  return output;
}

export function buildNarrationTtsPrompt(language, text) {
  const selectedLanguage = language || "English";
  const languageDirection = /marathi/i.test(selectedLanguage)
    ? "Use fluent, natural Maharashtra Marathi pronunciation. Preserve correct Marathi dental and retroflex consonants, vowel length, anusvara and conjunct consonants; do not drift into Hindi pronunciation or an artificial translated accent. Keep every Marathi word clear and grammatically faithful."
    : "Use the selected language's natural pronunciation, stress and connected speech; do not impose another language's accent.";
  return "Read this narration naturally in " + selectedLanguage + " as a professional cinematic storyteller. Keep a clear, warm, human conversational voice at an unhurried pace (about 0.9x normal conversation), with clean articulation and natural breaths. Do not rush, swallow endings, flatten syllables or sound robotic. Apply emotion to the meaning of each sentence: curious lines should sound genuinely inquisitive; discoveries should carry wonder; mystery should build controlled tension; important revelations should gain emphasis; emotional moments should soften; transitions should relax. Use brief natural pauses after strong hooks, questions and revelations, and vary pitch, intensity and rhythm without melodrama. Maintain consistent narrator identity and intelligibility. " + languageDirection + " Do not add channel names, studio names, brand slogans, greetings or promotional sign-offs. Keep the narration story-only and never speak the words UNTRACED or UNTRACED AI Studio as branding. Do not add, omit, paraphrase or reorder any other spoken words.\n\n" + text;
}

export function buildCharacterDialogueTtsPrompt(language, turn) {
  return "Speak only this exact " + (language || "English") + " dialogue. Keep the character voice identity stable. Use a relaxed, natural conversational pace, noticeably unhurried (approximately 0.85x normal speed); articulate every word clearly and do not rush or squeeze syllables together. Follow the emotion and delivery direction without becoming unnaturally slow or robotic. Delivery direction: " + turn.style + ". Do not speak the direction or add any words:\n\n" + turn.text;
}
export function parseTtsRetryDelayMs(value, now = Date.now()) {
  const raw = String(value || "").trim();
  if (!raw) return 30_000;
  const numeric = Number(raw);
  if (Number.isFinite(numeric) && numeric >= 0) return Math.max(1_000, Math.min(120_000, numeric * 1_000));
  const hint = raw.match(/retry after\s+(\d+(?:\.\d+)?)\s*(milliseconds?|ms|seconds?|secs?|s|minutes?|mins?|m)?/i)
    || raw.match(/^(\d+(?:\.\d+)?)\s*(milliseconds?|ms|seconds?|secs?|s|minutes?|mins?|m)$/i);
  if (hint) {
    const unit = String(hint[2] || "s").toLowerCase();
    const multiplier = unit.startsWith("ms") || unit.startsWith("millisecond") ? 1
      : unit === "m" || unit.startsWith("min") ? 60_000 : 1_000;
    return Math.max(1_000, Math.min(120_000, Number(hint[1]) * multiplier));
  }
  const date = Date.parse(raw);
  if (Number.isFinite(date)) return Math.max(1_000, Math.min(120_000, date - now));
  return 30_000;
}

export async function generateNarrationAudio(env, project, onProgress = async () => {}) {
  const script = scriptFor(project);
  if (!env.GOOGLE_API_KEY) throw new Error("Google AI Studio key is not configured. Gemini TTS requires GOOGLE_API_KEY; Groq cannot generate audio.");
  // Shorter requests reduce upstream generation time and make transient 524s less likely.
  const chunks = splitForSpeech(script, 1200);
  const pcmParts = [];
  for (let i = 0; i < chunks.length; i += 1) {
    await onProgress(`Generating narration audio part ${i + 1} of ${chunks.length}...`);
    const model = env.GEMINI_TTS_MODEL || "gemini-2.5-flash-preview-tts";
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`;
    const requestBody = JSON.stringify({
      contents: [{ parts: [{ text: buildNarrationTtsPrompt(project.script?.language, chunks[i]) }] }],
      generationConfig: { responseModalities: ["AUDIO"], speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: project.voice_profile?.narrator_voice || env.GEMINI_TTS_VOICE || "Kore" } } } }
    });
    let response = null;
    let lastNetworkError = null;
    const retryableStatuses = new Set([429, 500, 502, 503, 504, 524]);
    for (let attempt = 1; attempt <= 3; attempt += 1) {
      try {
        response = null;
        response = await fetch(url, {
          method: "POST",
          headers: { "content-type": "application/json", "x-goog-api-key": env.GOOGLE_API_KEY },
          body: requestBody
        });
        if (response.ok || !retryableStatuses.has(response.status) || attempt === 3) break;
        let retryHint = response.headers.get("retry-after");
        let providerMessage = "";
        try {
          const retryBody = await response.clone().json();
          providerMessage = String(retryBody?.error?.message || "");
          retryHint = retryHint || retryBody?.error?.details?.find?.((item) => item?.retryDelay)?.retryDelay;
        } catch {}
        if (!retryHint && providerMessage) retryHint = providerMessage;
        const delayMs = response.status === 429 ? parseTtsRetryDelayMs(retryHint) : Math.min(15_000, 1_500 * attempt);
        await onProgress(response.status === 429
          ? `Narration provider rate-limited this request; waiting ${Math.ceil(delayMs / 1000)}s before retrying part ${i + 1} (attempt ${attempt + 1}/3)...`
          : `Narration service temporary HTTP ${response.status}; retrying part ${i + 1} (attempt ${attempt + 1}/3)...`);
        await new Promise((resolve) => setTimeout(resolve, delayMs));
      } catch (error) {
        if (response) throw error;
        lastNetworkError = error;
        if (attempt === 3) throw new Error(`Gemini TTS network request failed after 3 attempts: ${error?.message || error}`);
        await onProgress(`Narration network timeout; retrying part ${i + 1} (attempt ${attempt + 1}/3)...`);
        await new Promise((resolve) => setTimeout(resolve, 1500 * attempt));
      }
    }
    if (!response) throw new Error(`Gemini TTS request failed: ${lastNetworkError?.message || "no response"}`);
    let body = {};
    try { body = await response.json(); } catch {}
    const usage = body?.usageMetadata || {};
    await recordUsage(env, {
      request_id: crypto.randomUUID(),
      user_id: String(project.owner_user_id || "system"),
      project_id: project.project_id || null,
      model: "gemini_tts:" + model,
      usage_type: "tts",
      status: response.ok ? "success" : "failed",
      prompt_tokens: Number(usage.promptTokenCount || 0),
      output_tokens: Number(usage.candidatesTokenCount || 0),
      total_tokens: Number(usage.totalTokenCount || 0),
      error_code: response.ok ? null : "http_" + response.status
    });
    if (!response.ok) throw new Error(body?.error?.message || `Gemini TTS failed with HTTP ${response.status} after retries`);
    const part = body?.candidates?.[0]?.content?.parts?.find((item) => item.inlineData?.data);
    if (!part) throw new Error(`Gemini TTS returned no audio for part ${i + 1}. Check TTS model access/quota.`);
    const binary = atob(part.inlineData.data);
    const bytes = new Uint8Array(binary.length);
    for (let j = 0; j < binary.length; j += 1) bytes[j] = binary.charCodeAt(j);
    pcmParts.push(bytes);
  }
  const total = pcmParts.reduce((sum, part) => sum + part.length, 0);
  const pcm = new Uint8Array(total);
  let offset = 0;
  for (const part of pcmParts) { pcm.set(part, offset); offset += part.length; }
  const durationSeconds = Number((total / (24000 * 2)).toFixed(3));
  const minimumDuration = minimumNarrationDurationSeconds(script);
  if (durationSeconds < minimumDuration) {
    throw new Error(
      "Narration TTS appears truncated: generated " + durationSeconds + "s for "
      + script.trim().split(/\\s+/).filter(Boolean).length + " script words; minimum safe duration is "
      + minimumDuration.toFixed(2) + "s. Do not render an incomplete narration track."
    );
  }
  return { audio: pcmToWav(pcm), filename: `UNTRACED_${project.project_id}.wav`, parts: chunks.length, bytes: total + 44, duration_seconds: durationSeconds };
}


const CHARACTER_TTS_VOICES = ["Puck", "Charon", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr", "Kore"];

export function extractSpokenDialogueText(line, speakerName = "") {
  let text = String(line?.text || "").trim();
  if (!text) return "";
  const speaker = String(line?.speaker_name || speakerName || "").trim();
  if (speaker && text.toLocaleLowerCase().startsWith(speaker.toLocaleLowerCase())) {
    const remainder = text.slice(speaker.length);
    if (/^[:：-]\s*/u.test(remainder)) text = remainder.replace(/^[:：-]\s*/u, "");
  }
  // Bracketed production directions belong to acting metadata, not speech.
  text = text.replace(/\[[^\]]*\]/gu, " ");
  // Remove clearly marked parenthetical acting cues; retain ordinary spoken asides.
  text = text.replace(/\((?:whispers?|shouts?|yells?|angrily|sadly|softly|laughs?|sighs?|cries?|gasps?|pauses?|[a-z -]{1,28}pause)[^)]*\)/giu, " ");
  return text.replace(/\s+/gu, " ").trim();
}

function normalizeDialogueForMatch(value) {
  return String(value || "").normalize("NFKC").toLocaleLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ").replace(/\s+/gu, " ").trim();
}

export function isDialogueExplicitlyInApprovedScript(script, line) {
  const spoken = extractSpokenDialogueText(line, line?.speaker_name);
  const needle = normalizeDialogueForMatch(spoken);
  const haystack = normalizeDialogueForMatch(script);
  if (!needle || !haystack) return false;
  return (" " + haystack + " ").includes(" " + needle + " ");
}

// Character speech must be removed from the narrator's TTS input. The approved
// script remains intact for storyboarding; only the narrator audio pass uses
// this derived, deterministic text.
export function buildNarrationOnlyScript(project) {
  const original = String(project?.files?.["scripts/narration.txt"] || "");
  if (!original.trim()) throw new Error("Approved narration script is missing from this project.");
  let narration = original;
  const scenes = Array.isArray(project?.production?.scenes) ? project.production.scenes : [];
  const removals = [];
  for (const scene of scenes) {
    for (const line of (Array.isArray(scene?.dialogues) ? scene.dialogues : [])) {
      const spoken = extractSpokenDialogueText(line, line?.speaker_name);
      if (!spoken || !isDialogueExplicitlyInApprovedScript(original, line)) continue;
      removals.push({ spoken, speaker: String(line?.speaker_name || "").trim() });
    }
  }
  // Longest first prevents a short utterance from partially consuming a longer one.
  removals.sort((a, b) => b.spoken.length - a.spoken.length);
  for (const item of removals) {
    const phrase = item.spoken.split(/\s+/u).map((word) => word.replace(/[.*+?^${}()|[\]\\]/gu, "\\export function extractSpokenDialogueText(line, speakerName = "") {
  let text = String(line?.text || "").trim();
  if (!text) return "";
  const speaker = String(line?.speaker_name || speakerName || "").trim();
  if (speaker && text.toLocaleLowerCase().startsWith(speaker.toLocaleLowerCase())) {
    const remainder = text.slice(speaker.length);
    if (/^[:：-]\s*/u.test(remainder)) text = remainder.replace(/^[:：-]\s*/u, "");
  }
  // Bracketed production directions belong to acting metadata, not speech.
  text = text.replace(/\[[^\]]*\]/gu, " ");
  // Remove clearly marked parenthetical acting cues; retain ordinary spoken asides.
  text = text.replace(/\((?:whispers?|shouts?|yells?|angrily|sadly|softly|laughs?|sighs?|cries?|gasps?|pauses?|[a-z -]{1,28}pause)[^)]*\)/giu, " ");
  return text.replace(/\s+/gu, " ").trim();
}
")).join("\\s+");
    const speakerPrefix = item.speaker
      ? "(?:^|[\\r\\n])\\s*" + item.speaker.replace(/[.*+?^${}()|[\]\\]/gu, "\\export function extractSpokenDialogueText(line, speakerName = "") {
  let text = String(line?.text || "").trim();
  if (!text) return "";
  const speaker = String(line?.speaker_name || speakerName || "").trim();
  if (speaker && text.toLocaleLowerCase().startsWith(speaker.toLocaleLowerCase())) {
    const remainder = text.slice(speaker.length);
    if (/^[:：-]\s*/u.test(remainder)) text = remainder.replace(/^[:：-]\s*/u, "");
  }
  // Bracketed production directions belong to acting metadata, not speech.
  text = text.replace(/\[[^\]]*\]/gu, " ");
  // Remove clearly marked parenthetical acting cues; retain ordinary spoken asides.
  text = text.replace(/\((?:whispers?|shouts?|yells?|angrily|sadly|softly|laughs?|sighs?|cries?|gasps?|pauses?|[a-z -]{1,28}pause)[^)]*\)/giu, " ");
  return text.replace(/\s+/gu, " ").trim();
}
") + "\\s*[:：-]\\s*"
      : "";
    const pattern = new RegExp(speakerPrefix + "[“”‘’\\\"']?\\s*" + phrase + "[“”‘’\\\"']?", "giu");
    narration = narration.replace(pattern, " ");
  }
  narration = narration.split(/\\r?\\n/u)
    .filter((line) => !/^\\s*[A-Za-z][A-Za-z0-9 _-]{0,32}\\s*[:：-]\\s*$/u.test(line))
    .join("\\n")
    .replace(/[“”‘’]/gu, " ")
    .replace(/\\s+/gu, " ").trim();
  return narration;
}

export function buildCharacterDialogueTurns(project, narratorVoice = "Kore") {
  const characters = Array.isArray(project?.production?.character_bible?.characters)
    ? project.production.character_bible.characters : [];
  const scenes = Array.isArray(project?.production?.scenes) ? project.production.scenes : [];
  if (!scenes.length) return [];
  const byId = new Map(characters.map((character) => [
    String(character.id || character.character_id || "").trim(),
    character
  ]));
  const usedVoices = new Set([String(narratorVoice || "Kore")]);
  // A voice belongs to a character, not to an individual dialogue line.
  // Reusing it across that character's scenes prevents long scripts from
  // exhausting the finite prebuilt voice list.
  const voiceByCharacter = new Map();
  const turns = [];
  for (const scene of [...scenes].sort((a, b) => Number(a.scene) - Number(b.scene))) {
    for (const [index, line] of (Array.isArray(scene.dialogues) ? scene.dialogues : []).entries()) {
      const speakerId = String(line?.speaker_id || "").trim();
      const character = byId.get(speakerId);
      if (!speakerId || !character) {
        throw new Error("Dialogue in scene " + String(scene.scene) + " references an unknown character speaker_id: " + speakerId);
      }
      const speakerName = String(line.speaker_name || character.name || speakerId);
      const spokenText = extractSpokenDialogueText(line, speakerName);
      if (!spokenText) continue;
      const profile = character.voice_profile || {};
      let voiceName = voiceByCharacter.get(speakerId);
      if (!voiceName) {
        const requested = String(profile.gemini_voice_name || "").trim();
        voiceName = requested && !usedVoices.has(requested)
          ? requested
          : CHARACTER_TTS_VOICES.find((voice) => !usedVoices.has(voice));
        if (!voiceName) {
          // The prebuilt voice catalog is finite. Once every distinct voice is
          // assigned, reuse one deterministically so large casts never stop TTS.
          const reusableVoices = CHARACTER_TTS_VOICES.filter((voice) => voice !== String(narratorVoice || "Kore"));
          const pool = reusableVoices.length ? reusableVoices : CHARACTER_TTS_VOICES;
          const stableIndex = [...speakerId].reduce((hash, character) => ((hash * 31) + character.charCodeAt(0)) >>> 0, 7) % pool.length;
          voiceName = pool[stableIndex];
        }
        usedVoices.add(voiceName);
        voiceByCharacter.set(speakerId, voiceName);
      }
      const emotion = String(line.emotion || "neutral").trim();
      const delivery = String(line.delivery || profile.speaking_style || "natural conversational delivery").trim();
      turns.push({
        scene: Number(scene.scene) || 0,
        line: index + 1,
        speaker_id: speakerId,
        speaker_name: speakerName,
        text: spokenText,
        voice_name: voiceName,
        emotion,
        delivery,
        style: [profile.pitch && profile.pitch + " pitch", profile.timbre, profile.accent, emotion + " emotion", delivery].filter(Boolean).join(", ").slice(0, 500),
        lip_sync_required: line.lip_sync_required !== false
      });
    }
  }
  return turns;
}

export function buildPendingMithiDialogueCheckpoint(project, narratorVoice = "Kore", queuedAt = new Date().toISOString()) {
  const turns = buildCharacterDialogueTurns(project, narratorVoice);
  if (!turns.length) return null;
  return {
    status: "pending_cpu_tts",
    provider: "Mithi v1 Edge",
    model_id: "Oomni/mithi-v1-edge",
    track_type: "scene_aligned_character_dialogue",
    turns: turns.length,
    language: String(project?.script?.language || "unknown"),
    queued_at: queuedAt
  };
}

export function getDialoguePauseSeconds(previousTurn, nextTurn) {
  if (!previousTurn || !nextTurn) return 0;
  const previousText = String(previousTurn.text || "").trim();
  const emotion = String(previousTurn.emotion || "").toLocaleLowerCase();
  const delivery = String(previousTurn.delivery || "").toLocaleLowerCase();
  let pause = 0.5;
  if (Number(previousTurn.scene) !== Number(nextTurn.scene)) pause = 0.75;
  if (/[?？]$/.test(previousText)) pause = Math.max(pause, 0.7);
  if (/[!！]$/.test(previousText)) pause = Math.max(pause, 0.65);
  if (/(…|\.\.\.)$/.test(previousText)) pause = Math.max(pause, 0.9);
  if (/(sad|fear|afraid|angry|shocked|serious|suspense|grief|emotional)/.test(emotion + " " + delivery)) {
    pause = Math.max(pause, 0.85);
  }
  if (/(hesitant|pause|thoughtful|whisper)/.test(delivery)) pause = Math.max(pause, 0.7);
  return Math.min(1.2, pause);
}

export async function generateCharacterDialogueAudio(env, project, onProgress = async () => {}) {
  const turns = buildCharacterDialogueTurns(project, project.voice_profile?.narrator_voice || env.GEMINI_TTS_VOICE || "Kore");
  if (!turns.length) return null;
  if (!env.GOOGLE_API_KEY) throw new Error("Google AI Studio key is not configured; character dialogue TTS cannot run.");
  const model = env.GEMINI_TTS_MODEL || "gemini-2.5-flash-preview-tts";
  // TTS requests are independent, but their audio must be reassembled in script order.
  // Keep concurrency deliberately low to avoid provider rate limits and memory spikes.
  const requestedConcurrency = Math.floor(Number(env.GEMINI_TTS_CONCURRENCY) || 2);
  const concurrency = Math.max(1, Math.min(3, requestedConcurrency));
  await onProgress("Generating " + turns.length + " character dialogue turns (parallel workers: " + concurrency + ")…");
  let completedTurns = 0;
  let progressQueue = Promise.resolve();
  const audioByTurn = await mapWithConcurrency(turns, concurrency, async (turn) => {
    const requestId = crypto.randomUUID();
    const response = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent`, {
      method: "POST",
      headers: { "content-type": "application/json", "x-goog-api-key": env.GOOGLE_API_KEY },
      body: JSON.stringify({
        contents: [{ parts: [{ text: buildCharacterDialogueTtsPrompt(project.script?.language, turn) }] }],
        generationConfig: {
          responseModalities: ["AUDIO"],
          speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: turn.voice_name } } }
        }
      })
    });
    let body = {};
    try { body = await response.json(); } catch {}
    const usage = body?.usageMetadata || {};
    await recordUsage(env, {
      request_id: requestId, user_id: String(project.owner_user_id || "system"),
      project_id: project.project_id || null, model: "gemini_tts:" + model,
      usage_type: "character_dialogue_tts", status: response.ok ? "success" : "failed",
      prompt_tokens: Number(usage.promptTokenCount || 0),
      output_tokens: Number(usage.candidatesTokenCount || 0),
      total_tokens: Number(usage.totalTokenCount || 0),
      error_code: response.ok ? null : "http_" + response.status
    });
    if (!response.ok) throw new Error(body?.error?.message || "Character dialogue TTS failed with HTTP " + response.status);
    const part = body?.candidates?.[0]?.content?.parts?.find((item) => item.inlineData?.data);
    if (!part) throw new Error("Character dialogue TTS returned no audio for " + turn.speaker_name + ".");
    const binary = atob(part.inlineData.data);
    const bytes = new Uint8Array(binary.length);
    for (let j = 0; j < binary.length; j += 1) bytes[j] = binary.charCodeAt(j);
    const done = ++completedTurns;
    progressQueue = progressQueue.then(() => onProgress("Character dialogue audio completed " + done + "/" + turns.length + "…"));
    await progressQueue;
    return bytes;
  });
  const pcmParts = [];
  for (let index = 0; index < turns.length; index += 1) {
    pcmParts.push(audioByTurn[index]);
    if (index < turns.length - 1) {
      const pauseSeconds = getDialoguePauseSeconds(turns[index], turns[index + 1]);
      if (pauseSeconds > 0) pcmParts.push(new Uint8Array(Math.round(24000 * 2 * pauseSeconds)));
    }
  }
  const total = pcmParts.reduce((sum, part) => sum + part.length, 0);
  const pcm = new Uint8Array(total);
  let offset = 0;
  for (const part of pcmParts) { pcm.set(part, offset); offset += part.length; }
  return {
    audio: pcmToWav(pcm), filename: `UNTRACED_${project.project_id}_character_dialogue.wav`,
    turns: turns.map(({ text, ...turn }) => turn), bytes: total + 44,
    duration_seconds: Number((total / (24000 * 2)).toFixed(3)),
    track_type: "character_dialogue_preview_separate_from_narrator"
  };
}


export function buildFlowManifest(project) {
  const bible = project?.production?.character_bible;
  const scenes = project?.production?.scenes;
  if (!bible || !Array.isArray(bible.characters) || !bible.characters.length) {
    throw new Error("The saved character bible is missing. Run /produce first.");
  }
  if (!Array.isArray(scenes) || !scenes.length) {
    throw new Error("No saved scene prompts are available. Run /produce first.");
  }
  const mapped = scenes
    .slice()
    .sort((a, b) => Number(a.scene) - Number(b.scene))
    .map((scene) => ({
      scene: Number(scene.scene),
      filename: `scene_${String(Number(scene.scene)).padStart(3, "0")}.png`,
      prompt: [bible.visual_style, scene.image_prompt].filter(Boolean).join(". "),
      negative_prompt: [bible.global_negative_prompt, scene.negative_prompt].filter(Boolean).join(", "),
      characters: Array.isArray(scene.characters) ? scene.characters : [],
      narration_beat: String(scene.narration_beat || ""),
      narration_required: scene.narration_required !== false,
      heading: String(scene.heading || ""),
      shot_type: String(scene.shot_type || scene.shot || ""),
      camera_angle: String(scene.camera_angle || ""),
      camera_movement: String(scene.camera_movement || scene.camera || ""),
      character_action: String(scene.character_action || scene.visual_action || scene.action || ""),
      location: String(scene.location || ""),
      transition: String(scene.transition || ""),
      dialogues: Array.isArray(scene.dialogues) ? scene.dialogues : [],
      soundscape: scene.soundscape || { ambience: "natural scene ambience", sound_effects: [], music_mood: "none", silence_beats: [] },
      status: "pending",
    }));
  if (mapped.some((scene) => !Number.isInteger(scene.scene) || !scene.prompt.trim())) {
    throw new Error("A saved scene has an invalid number or empty image prompt.");
  }
  const audioDuration = Number(project?.voice?.duration_seconds || 0);
  const wordTimestamps = project?.voice?.word_timestamps || project?.voice?.alignment?.word_timestamps || null;
  const timedScenes = audioDuration > 0
    ? (Array.isArray(wordTimestamps) && wordTimestamps.length
      ? allocateSceneTimingsFromWordTimestamps(mapped, wordTimestamps, audioDuration)
      : allocateSceneTimings(mapped, audioDuration))
    : mapped;
  return {
    project_id: project.project_id,
    topic: project.topic,
    created_at: new Date().toISOString(),
    character_bible: bible,
    audio_duration_seconds: audioDuration > 0 ? audioDuration : null,
    audio_timing_source: audioDuration > 0
      ? (Array.isArray(wordTimestamps) && wordTimestamps.length ? "word_level_forced_alignment" : "estimated_narration_weighted")
      : "not_available",
    scenes: timedScenes,
    status: "assets_pending",
    render_mode: "owned_2d_anime_animation",
    visual_style_contract: {
      image_style: "hand_drawn_2d_anime_film",
      animation_required: true,
      use_scene_images_as_reference_art_not_static_slides: true,
      slideshow_fallback: false,
      required_per_scene: ["approved_2d_keyframe", "character_rig_assets", "background_layers", "character_placement", "motion_tracks", "camera_keyframes", "transition", "audio_timing"],
      character_identity_lock: true,
      audio_dialogue_lip_sync: "phoneme_or_viseme_timed_when_dialogue_is_present"
    }
  };
}


/**
 * Compile the timed Flow manifest into a studio-style animatic timeline.
 * This is a timing/storyboard plan, not a rendered video preview.
 */
export function buildAnimaticTimeline(manifest) {
  if (!manifest || !Array.isArray(manifest.scenes) || !manifest.scenes.length) {
    throw new Error("Animatic requires a non-empty timed scene manifest.");
  }
  const clean = (value, max = 300) => String(value || "").trim().slice(0, max);
  const visual = [];
  const narration = [];
  const dialogue = [];
  const sound = [];
  let estimatedCursor = 0;
  for (const scene of manifest.scenes) {
    const sceneNo = Number(scene.scene);
    const suppliedStart = Number(scene.start_seconds);
    const suppliedEnd = Number(scene.end_seconds);
    const suppliedDuration = Number(scene.duration_seconds);
    const hasValidTiming = Number.isFinite(suppliedStart) && Number.isFinite(suppliedEnd) && suppliedEnd > suppliedStart;
    const hasAnyTiming = scene.start_seconds != null || scene.end_seconds != null;
    if (!Number.isInteger(sceneNo) || sceneNo < 1) {
      throw new Error("Animatic scene " + String(scene.scene) + " has invalid scene identity.");
    }
    if (hasAnyTiming && !hasValidTiming) {
      throw new Error("Animatic scene " + String(scene.scene) + " has invalid timing.");
    }
    const start = hasValidTiming ? suppliedStart : estimatedCursor;
    const duration = hasValidTiming ? suppliedEnd - suppliedStart : (suppliedDuration > 0 ? suppliedDuration : 7);
    const end = hasValidTiming ? suppliedEnd : start + duration;
    estimatedCursor = end;
    visual.push({
      scene: sceneNo,
      start_seconds: start,
      end_seconds: end,
      duration_seconds: Number((duration > 0 ? duration : end - start).toFixed(3)),
      shot_type: clean(scene.shot_type, 80),
      camera_angle: clean(scene.camera_angle, 100),
      camera_movement: clean(scene.camera_movement || scene.camera, 160),
      action: clean(scene.character_action || scene.visual_action || scene.action, 240),
      location: clean(scene.location, 180),
      image_prompt: clean(scene.prompt, 900),
      keyframe_status: "pending",
      animation_status: "pending",
      transition: clean(scene.transition, 120)
    });
    if (scene.narration_required !== false && clean(scene.narration_beat, 1200)) {
      narration.push({
        scene: sceneNo, start_seconds: start, end_seconds: end,
        text: clean(scene.narration_beat, 1200), timing_source: scene.timing_source || manifest.audio_timing_source
      });
    }
    for (const line of Array.isArray(scene.dialogues) ? scene.dialogues : []) {
      dialogue.push({
        scene: sceneNo, start_seconds: start, end_seconds: end,
        speaker_id: clean(line.speaker_id, 80),
        speaker_name: clean(line.speaker_name, 100),
        text: clean(line.text, 700),
        emotion: clean(line.emotion, 40),
        lip_sync_required: line.lip_sync_required !== false,
        timing_source: "scene_interval_estimate_pending_phoneme_alignment"
      });
    }
    sound.push({
      scene: sceneNo, start_seconds: start, end_seconds: end,
      ambience: clean(scene.soundscape?.ambience, 180),
      sound_effects: (Array.isArray(scene.soundscape?.sound_effects) ? scene.soundscape.sound_effects : [])
        .slice(0, 8).map((cue) => ({
          cue: clean(cue.cue, 160), timing: clean(cue.timing, 80), intensity: clean(cue.intensity, 20)
        })),
      music_mood: clean(scene.soundscape?.music_mood, 100),
      silence_beats: (Array.isArray(scene.soundscape?.silence_beats) ? scene.soundscape.silence_beats : [])
        .slice(0, 6).map((beat) => clean(beat, 80))
    });
  }
  return {
    schema_version: 1,
    status: "ready",
    preview_mode: "timing_and_storyboard_plan",
    rendered_preview: false,
    project_id: manifest.project_id,
    topic: manifest.topic,
    runtime_seconds: Number(manifest.audio_duration_seconds || visual[visual.length - 1].end_seconds),
    frame_rate: 24,
    timing_source: manifest.audio_timing_source && manifest.audio_timing_source !== "not_available"
      ? manifest.audio_timing_source
      : "estimated_scene_pacing_7s",
    scene_count: visual.length,
    tracks: { visual, narration, dialogue, sound },
    created_at: new Date().toISOString()
  };
}


function normalizeAlignedWord(value) {
  return String(value || "").normalize("NFKC").toLocaleLowerCase()
    .replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "");
}

/**
 * Use externally forced-aligned word timestamps when available.
 * This function does not invent alignment: every narration token must match
 * the aligned transcript in order, otherwise callers must keep the project
 * blocked or use the explicitly marked estimated-timing fallback.
 */
export function allocateSceneTimingsFromWordTimestamps(scenes, wordTimestamps, audioDurationSeconds) {
  if (!Array.isArray(scenes) || !scenes.length) {
    throw new Error("At least one scene is required for word-aligned timing.");
  }
  if (!Array.isArray(wordTimestamps) || !wordTimestamps.length) {
    throw new Error("Word-level alignment timestamps are required.");
  }
  const duration = Number(audioDurationSeconds);
  if (!Number.isFinite(duration) || duration <= 0) {
    throw new Error("Audio duration must be a positive number.");
  }

  const aligned = wordTimestamps.map((entry, index) => {
    if (!entry || typeof entry !== "object") throw new Error("Aligned word " + (index + 1) + " is invalid.");
    const word = normalizeAlignedWord(entry.word ?? entry.text);
    const start = Number(entry.start_seconds ?? entry.start);
    const end = Number(entry.end_seconds ?? entry.end);
    if (!word || !Number.isFinite(start) || !Number.isFinite(end) ||
        start < 0 || end <= start || end > duration + 0.05) {
      throw new Error("Aligned word " + (index + 1) + " has invalid text or timestamps.");
    }
    if (index && start < Number(wordTimestamps[index - 1].end_seconds ?? wordTimestamps[index - 1].end) - 0.001) {
      throw new Error("Word-level alignment timestamps must be chronological and non-overlapping.");
    }
    return { word, start_seconds: start, end_seconds: end };
  });

  let cursor = 0;
  let previousEnd = 0;
  const timed = scenes.map((scene, index) => {
    const source = String(scene?.narration_beat || scene?.narration_text || "").trim();
    if (!source && scene?.narration_required !== false) {
      throw new Error("Scene " + (index + 1) + " is missing narration text for word alignment.");
    }
    const tokens = source.split(/\s+/).map(normalizeAlignedWord).filter(Boolean);
    if (!tokens.length) {
      const silentStart = Number(scene?.start_seconds);
      const silentEnd = Number(scene?.end_seconds);
      if (scene?.narration_required !== false || !Number.isFinite(silentStart) ||
          !Number.isFinite(silentEnd) || silentStart < previousEnd || silentEnd <= silentStart ||
          silentEnd > duration + 0.05) {
        throw new Error("Silent scene " + (scene?.scene || index + 1) +
          " requires explicit, ordered start_seconds and end_seconds.");
      }
      previousEnd = silentEnd;
      return { ...scene, start_seconds: Number(silentStart.toFixed(3)),
        end_seconds: Number(silentEnd.toFixed(3)),
        duration_seconds: Number((silentEnd - silentStart).toFixed(3)),
        timing_source: "authored_silent_interval" };
    }
    let first = -1;
    for (let start = cursor; start <= aligned.length - tokens.length; start += 1) {
      if (tokens.every((token, offset) => aligned[start + offset].word === token)) {
        first = start;
        break;
      }
    }
    if (first < 0) {
      throw new Error("Scene " + (scene?.scene || index + 1) +
        " narration could not be matched to the aligned audio transcript; refusing estimated lip-sync timing.");
    }
    const last = first + tokens.length - 1;
    const start_seconds = aligned[first].start_seconds;
    const end_seconds = aligned[last].end_seconds;
    if (index && start_seconds < previousEnd - 0.001) {
      throw new Error("Scene word-aligned intervals overlap or are out of order.");
    }
    cursor = last + 1;
    previousEnd = end_seconds;
    return {
      ...scene,
      start_seconds: Number(start_seconds.toFixed(3)),
      end_seconds: Number(end_seconds.toFixed(3)),
      duration_seconds: Number((end_seconds - start_seconds).toFixed(3)),
      timing_source: "word_level_forced_alignment"
    };
  });
  return timed;
}
