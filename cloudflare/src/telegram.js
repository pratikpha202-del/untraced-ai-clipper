import { buildScriptPrompt, createProjectManifest, parseStoryRequest, splitMessage } from "./logic.js";
import { buildDiagnostics, collectProjectErrors } from "./diagnostics.js";
import { recordUsage, usageSummary, buildProjectEta } from "./usage.js";
import { generateWithFallback } from "./ai.js";
import { parseCommentaryCommand, buildCommentaryPrompt, validateCommentaryScript } from "./commentary.js";
import { detectImageMimeType, reviewGeneratedImage } from "./image_quality.js";
import { downloadTelegramSceneImage, isUnsupportedTelegramImageError, selectSceneImageSource } from "./telegram_image_source.js";
import { generateNarrationAudio, buildPendingMithiDialogueCheckpoint, generateProductionPack, buildFlowManifest, selectNextImageBatch, selectNextScenePromptBatch, buildSceneCheckpointUpdate, estimateSceneCount, extractScriptScenes, buildStoryProductionBlueprint, buildAnimaticTimeline, mapWithConcurrency, claimScenePrompt, completeScenePromptClaim, releaseScenePromptClaim } from "./production.js";
import { getDepartmentCheckpoint, saveDepartmentCheckpoint, listDepartmentCheckpoints, createScriptVersion } from "./department_checkpoints.js";
import { buildProjectJsonMutations, buildProjectJsonUpdateExpression, chunkProjectJsonMutations } from "./project_json_patch.js";
import { normalizeRenderStageEvent, updateRenderPipelineStages } from "./render_stage_events.js";
import { heartbeatProductionWorkflowLock } from "./production_lock.js";
import { createProductionResumeWorkflowId } from "./workflow_ids.js";
import { createOrInspectWorkflow } from "./workflow_recovery.js";
import { shouldSkipRenderDispatch, isEligibleForAutoRenderRecovery } from "./production_supervisor.js";
import { describeActiveProject, buildSeriesPartRecord, canStartNextSeriesPart } from "./project_lifecycle.js";
import { beginWizard, beginStoryWizard, cancelWizard, backWizard, hasWizardState, handleWizardText, handleWizardCallback, handleStudioMenuCallback } from "./telegram_wizard.js";
import { SOCIAL_LINKS, adminUserId, isAdmin, ensureUserAccess, canUseBot, requestAdminApproval, listPendingAdminRequests, reviewAdminRequest } from "./access.js";
import { createYoutubeAuthorizationUrl } from "./youtube_oauth.js";
import { platformMetadataForProject, buildMetadataPrompt, parseMetadataPack, metadataReviewText, metadataReviewKeyboard, allMetadataApproved, hasExplicitPublishApproval } from "./publishing_metadata.js";
import { createYoutubePublishAuthorizationUrl, createGoogleDriveAuthorizationUrl, publishYoutubeDriveVideo, uploadPrivateDriveImage, downloadPrivateDriveImage, listDriveLibraryReferenceImages, selectDriveLibraryImageForScene, deriveRenderUploadToken } from "./youtube_publishing.js";
import { handleCharacterLibraryResolve } from "./character_library.js";
import { restoreCharacterAssetCheckpoints } from "./character_asset_storage.js";
import { resolveSceneImageReferencePolicy } from "./scene_image_reference_policy.js";
import { createMetaAuthorizationUrl } from "./meta_oauth.js";
import { fetchIndiaTopTrends } from "./india_trends.js";
import { prepareAdminCleanup, confirmAdminCleanup } from "./cleanup.js";
import { handleReelSwapperUpdate, handleReelSetupCallback, regenerateReelCreatorScript } from "./reel_swapper.js";
import { claimStudioProjectLock, releaseStudioProjectLock } from "./studio_project_lock.js";
import { enqueueStudioJob, startStudioJob, finishStudioJob, finishCurrentStudioProjectJob, requestProjectJobsCancellation } from "./studio_jobs.js";
const TELEGRAM_API = "https://api.telegram.org";

// Deferred visual QC is a production checkpoint, not an approval.
const imageCheckpointReady = (scene) => Boolean(
  scene?.drive_file_id && ["passed", "deferred"].includes(String(scene?.qc?.status || ""))
);

function requiredRenderAspects(project = {}) {
  const configured = project?.output_profile?.required_aspects;
  if (Array.isArray(configured)) {
    const valid = [...new Set(configured.map(String).filter((value) => ["9:16", "16:9", "4:5"].includes(value)))];
    if (valid.length) return valid;
  }
  // Existing projects retain their historic paired short + long output contract.
  return ["9:16", "16:9"];
}


export function buildBackgroundOnlyImagePrompt(scene, bible = {}) {
  const names = (bible.characters || []).flatMap((item) => [item?.name, item?.id, item?.character_id])
    .filter(Boolean).map((value) => String(value).trim()).filter(Boolean);
  let context = [scene?.location, scene?.background_description, scene?.environment_description, scene?.image_prompt]
    .filter(Boolean).join(". ");
  for (const name of names) {
    context = context.split(name).join(" ").split(name.toLowerCase()).join(" ").split(name.toUpperCase()).join(" ");
  }
  context = context
    .replace(/\b(?:people|person|persons|human|humans|character|characters|student|students|scholar|scholars|boy|boys|girl|girls|man|men|woman|women|teacher|teachers|guru|gurus|crowd|crowds|face|faces|portrait|portraits|figure|figures|silhouette|silhouettes)\b/gi, " ")
    .replace(/\b(?:walks?|walking|stands?|standing|sits?|sitting|runs?|running|looks?|looking|speaks?|speaking|holds?|holding|gestures?|gesturing|teaches?|teaching|studies|studying)\b/gi, " ")
    .replace(/\s+/g, " ").replace(/\s+([,.])/g, "$1").trim();
  return [
    "Create ONLY a clean, cinematic environment background plate for a premium hand-drawn 2D anime film.",
    "EMPTY ENVIRONMENT: absolutely no people, humans, students, teachers, gurus, characters, faces, bodies, silhouettes, statues shaped like people, portraits, crowds, or human reflections.",
    "No foreground character, no character artwork, no text, no lettering, no logos, no watermark.",
    bible.visual_style || "premium hand-painted 2D anime environment art, detailed painterly background, cinematic light and atmospheric depth",
    context,
    "Compose clear foreground environment, midground architecture or landscape, and detailed distant background. Leave clean visual space where animated character PNGs will be composited later.",
    "Vertical 9:16 cinematic background, coherent perspective, rich environmental detail, professional illustrated lighting."
  ].filter(Boolean).join(" ").slice(0, 2048);
}
function hasStructurallyReadyCharacterPacks(project) {
  const characters = project.production?.character_bible?.characters || [];
  const packs = project.production?.character_assets || {};
  return characters.length > 0 && characters.every((character) => {
    const id = String(character.character_id || character.id || "");
    const pack = packs[id];
    const parts = Object.values(pack?.rig_parts || {}).filter((item) => item?.drive_file_id);
    return Boolean(pack?.reference?.drive_file_id && pack?.manifest?.drive_file_id && parts.length === 16);
  });
}


const SELECTABLE_PRODUCTION_STATUSES = new Set([
  "script_approved", "production_pack_generating", "production_pack_ready",
  "voice_generating", "voice_failed", "voice_ready", "flow_assets_pending",
  "images_ready"
]);

// images_ready is a downstream checkpoint. Allow selecting it for diagnostics
// even if legacy project JSON lost script.status; /produce and render dispatch
// retain their independent approved-script guards.
export function canSelectProjectForProduction(project) {
  if (!project || !SELECTABLE_PRODUCTION_STATUSES.has(project.status)) return false;
  return project.status === "images_ready" || project.script?.status === "approved";
}

// QC providers may return booleans or normalized strings. Treat only explicit
// true/"pass" as passed; unknown values remain failed/uncertain.
export function normalizeCharacterQcCheck(value) {
  if (value === true || (typeof value === "string" && value.trim().toLowerCase() === "pass")) return "pass";
  if (value === false || (typeof value === "string" && value.trim().toLowerCase() === "fail")) return "fail";
  return "unknown";
}


// Derive the continuation ID from its parent workflow. A durable-step retry
// must reuse the same ID (so an ambiguous create response cannot fan out jobs),
// while a later parent workflow gets a fresh ID for the same project/scene.
export function createImageResumeWorkflowId(projectId, nextScene, parentWorkflowId) {
  const projectToken = String(projectId || "").replace(/[^A-Za-z0-9_-]/g, "").slice(-32);
  const parentToken = String(parentWorkflowId || "").replace(/[^A-Za-z0-9_-]/g, "").slice(-24);
  const scene = Number(nextScene);
  if (!projectToken || !parentToken || !Number.isInteger(scene) || scene < 1) {
    throw new Error("Image resume requires a valid project ID, scene number, and parent workflow ID.");
  }
  return "image-resume-" + projectToken + "-" + scene + "-" + parentToken;
}

// Telegram bot replies stay plain text. Convert Markdown tables into readable
// text rows so clients never receive chart/table-style layouts.
function toTelegramPlainText(value) {
  const lines = String(value ?? "").replace(/\r/g, "").split("\n");
  const output = [];
  const isSeparator = (line) => /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
  const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
  for (let i = 0; i < lines.length; i += 1) {
    if (lines[i].includes("|") && i + 1 < lines.length && isSeparator(lines[i + 1])) {
      const headers = cells(lines[i]);
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        const values = cells(lines[i]);
        const fields = headers.map((header, index) => header ? header + ": " + (values[index] || "—") : "").filter(Boolean);
        output.push(fields.length ? "• " + fields.join("\n  ") : "• " + values.join(" — "));
        i += 1;
      }
      i -= 1;
      continue;
    }
    output.push(lines[i]);
  }
  return output.join("\n").trim();
}

async function telegram(env, method, payload, timeoutMs = 45000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${TELEGRAM_API}/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify(payload || {}), signal: controller.signal
    });
    const body = await response.json();
    if (!response.ok || !body.ok) throw new Error(body.description || `Telegram API ${method} failed`);
    return body.result;
  } finally { clearTimeout(timer); }
}

async function cancelActiveNewsRenderRuns(env) {
  const token = String(env?.GITHUB_ACTIONS_TOKEN || "");
  if (!token) return { cancelled: 0, error: "GITHUB_ACTIONS_TOKEN is not configured." };
  const repository = String(env?.GITHUB_REPOSITORY || "pratikpha202-del/untraced-ai-clipper");
  let cancelled = 0;
  for (const status of ["queued", "in_progress"]) {
    const response = await fetch("https://api.github.com/repos/" + repository + "/actions/workflows/news-cpu-render.yml/runs?status=" + status + "&per_page=100", {
      headers: { accept: "application/vnd.github+json", authorization: "Bearer " + token, "x-github-api-version": "2022-11-28", "user-agent": "UNTRACED-Cloudflare-Worker" }
    });
    if (!response.ok) throw new Error("News runner lookup failed (" + response.status + ").");
    const body = await response.json();
    for (const run of body.workflow_runs || []) {
      const stop = await fetch("https://api.github.com/repos/" + repository + "/actions/runs/" + Number(run.id) + "/cancel", {
        method: "POST", headers: { accept: "application/vnd.github+json", authorization: "Bearer " + token, "x-github-api-version": "2022-11-28", "user-agent": "UNTRACED-Cloudflare-Worker" }
      });
      if (stop.status === 202 || stop.status === 409) cancelled += 1;
      else throw new Error("News runner cancellation failed (" + stop.status + ").");
    }
  }
  return { cancelled };
}

async function cancelLatestNewsProject(env, chatId, userId) {
  const row = await env.DB.prepare(
    "SELECT project_id, mode, topic, status FROM commentary_projects WHERE user_id = ? AND status NOT IN ('rejected','cancelled','completed','published') ORDER BY updated_at DESC LIMIT 1"
  ).bind(String(userId)).first();
  if (!row) return false;
  const cancelledAt = new Date().toISOString();
  const rendering = ["render_queued", "rendering", "cancel_requested"].includes(String(row.status || ""));
  await requestProjectJobsCancellation(env.DB, row.project_id, String(userId));
  if (rendering) {
    await env.DB.prepare("UPDATE commentary_projects SET status = 'cancel_requested', stage = 'cancel_requested', updated_at = ? WHERE project_id = ? AND user_id = ? AND status IN ('render_queued','rendering','cancel_requested')")
      .bind(cancelledAt, row.project_id, String(userId)).run();
    try {
      const result = await cancelActiveNewsRenderRuns(env);
      await env.DB.prepare("UPDATE commentary_projects SET status = 'cancelled', stage = 'cancelled_by_user', updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'cancel_requested'")
        .bind(new Date().toISOString(), row.project_id, String(userId)).run();
      await finishCurrentStudioProjectJob(env.DB, row.project_id, String(userId), "cancelled", { errorCode: "project_cancelled" });
      await releaseStudioProjectLock(env.DB, row.project_id);
      await sendText(env, chatId, "🛑 " + String(row.mode || "News") + " render cancelled. GitHub runner jobs stopped: " + result.cancelled + ". Existing saved Drive files were not deleted.");
    } catch (error) {
      await sendText(env, chatId, "🟠 " + String(row.mode || "News") + " cancellation requested, but runner stop could not be verified: " + String(error?.message || error).slice(0, 180) + ". The upload checkpoint will reject this cancelled project.");
    }
  } else {
    await env.DB.prepare("UPDATE commentary_projects SET status = 'cancelled', stage = 'cancelled_by_user', updated_at = ? WHERE project_id = ? AND user_id = ? AND status NOT IN ('rejected','cancelled','completed','published')")
      .bind(cancelledAt, row.project_id, String(userId)).run();
    await releaseStudioProjectLock(env.DB, row.project_id);
    await sendText(env, chatId, "🛑 " + String(row.mode || "News") + " project cancelled. Topic: " + String(row.topic || "") + ".");
  }
  return true;
}

async function sendText(env, chatId, text, replyMarkup) {
  const chunks = splitMessage(toTelegramPlainText(text));
  for (let index = 0; index < chunks.length; index += 1) {
    const payload = { chat_id: chatId, text: chunks[index] };
    if (replyMarkup && index === chunks.length - 1) payload.reply_markup = replyMarkup;
    await telegram(env, "sendMessage", payload);
  }
}
export function classifyProductionProgressState(detail) {
  const value = String(detail || "");
  if (/failed|stopped|error/i.test(value)) return "🔴 NEEDS ATTENTION";
  // Waiting/paused language must take precedence over incidental words such as
  // "ready" in phrases like "waiting until this stage is ready".
  if (/pending|waiting|paused|checkpoint/i.test(value)) return "🟡 WAITING";
  if (/complete|ready|approved|delivered/i.test(value)) return "🟢 COMPLETED";
  return "🔵 WORKING";
}

async function updateProductionProgress(env, update, text, projectContext = null) {
  const callback = update?.callback_query;
  const msg = callback?.message;
  const chatId = Number(msg?.chat?.id || callback?.from?.id || update?.message?.chat?.id || 0);
  let project = projectContext;
  if (!project) {
    const ref = String(callback?.data || "").split(":")[1] || "";
    if (ref && env.DB) {
      const row = await env.DB.prepare("SELECT project_id FROM callback_refs WHERE ref = ?").bind(ref).first();
      if (row?.project_id) {
        const saved = await env.DB.prepare("SELECT project_json FROM projects WHERE project_id = ?").bind(row.project_id).first();
        if (saved?.project_json) { try { project = JSON.parse(saved.project_json); } catch {} }
      }
    }
  }
  const detail = String(text || "Production is running").slice(0, 2800);
  if (project?.project_id && update?.production_lock_owner) {
    const lockAlive = await heartbeatProductionWorkflowLock(
      env.DB,
      project.project_id,
      update.production_lock_owner,
      detail.slice(0, 80)
    );
    if (!lockAlive) throw new Error("Production workflow lock was lost; stopping this stage to prevent overlapping requests.");
  }
  // Always read the latest status pointer from D1. A production workflow may
  // hold an older project snapshot from before the user ran /status.
  let latestProject = project;
  let savedStatus = project?.telegram_status || {};
  if (project?.project_id && env.DB) {
    const latestRow = await env.DB.prepare("SELECT status, project_json FROM projects WHERE project_id = ?")
      .bind(project.project_id).first();
    if (latestRow?.status === "cleanup_cancelled" || latestRow?.status === "cancelled") throw new Error("This project was cancelled; stopping at the current durable checkpoint.");
    if (latestRow?.project_json) {
      try {
        latestProject = JSON.parse(latestRow.project_json);
        savedStatus = latestProject.telegram_status || savedStatus;
      } catch {}
      if (latestProject?.cleanup?.cancelled === true) throw new Error("Admin cleanup cancelled this project; stopping at the current durable checkpoint.");
    }
  }
  const messageId = Number(savedStatus.message_id || msg?.message_id || 0);
  const state = classifyProductionProgressState(detail);
  // Keep the active task visible while also showing the latest durable pipeline progress.
  const progress = calculateProductionProgress(latestProject || project || {});
  const eta = buildProjectEta(latestProject || project || {});
  const production = (latestProject || project || {}).production || {};
  const render = (latestProject || project || {}).render || {};
  const scenes = Array.isArray(production.scenes) ? production.scenes : [];
  const promptCount = scenes.filter((scene) => scene?.image_prompt).length;
  const target = Number(production.target_scene_count || 0);
  const body = [
    "🎬 UNTRACED AI STUDIO",
    state,
    "Project: " + String(project?.topic || project?.project_id || "Production"),
    "Project stage: " + String((latestProject || project || {}).status || "unknown"),
    "OVERALL PROGRESS: " + progress.percent + "%",
    ...progress.lines,
    "STORY COMPLETION ETA: " + eta.label,
    ...eta.lines,
    "Scene prompts saved: " + promptCount + (target ? "/" + target : ""),
    "Render: " + String(render.status || "not queued"),
    "",
    "CURRENT WORK",
    detail
  ].join("\n").slice(0, 3500);
  if (!chatId) return;
  let activeMessageId = messageId;
  if (activeMessageId) {
    try {
      await telegram(env, "editMessageText", { chat_id: chatId, message_id: activeMessageId, text: body, reply_markup: { inline_keyboard: [] } });
    } catch (error) {
      if (!/message is not modified/i.test(String(error?.message || error))) {
        console.warn("Production status edit failed; creating replacement status message", error);
        activeMessageId = 0;
      }
    }
  }
  if (!activeMessageId) {
    const sent = await telegram(env, "sendMessage", { chat_id: chatId, text: body, reply_markup: { inline_keyboard: [] } });
    activeMessageId = Number(sent?.message_id || 0);
  }
  if (project && activeMessageId) {
    latestProject.telegram_status = {
      ...savedStatus,
      chat_id: chatId,
      message_id: activeMessageId,
      current_work: detail,
      state,
      updated_at: new Date().toISOString()
    };
    // Update only project_json: telemetry must not refresh projects.updated_at and hide stale jobs from recovery.
    await env.DB.prepare("UPDATE projects SET project_json = ? WHERE project_id = ?")
      .bind(JSON.stringify(latestProject), project.project_id).run();
  }
}

export function buildStatusIdentityLines(project, checkedAt = new Date().toISOString()) {
  return [
    "Project ID: " + String(project?.project_id || "unknown"),
    "Status checked: " + String(checkedAt)
  ];
}

function calculateProductionProgress(project) {
  const production = project?.production || {};
  const render = project?.render || {};
  const scenes = Array.isArray(production.scenes) ? production.scenes : [];
  const target = Math.max(0, Number(production.target_scene_count || 0));
  const promptCount = scenes.filter((scene) => scene?.image_prompt).length;
  const imageCount = scenes.filter((scene) => imageCheckpointReady(scene)).length;
  const driveImageCount = scenes.filter((scene) => scene?.drive_file_id || scene?.source_image_checkpoint?.drive_file_id).length;
  const telegramImageCount = scenes.filter((scene) => scene?.image_file_id).length;
  const qcPendingCount = scenes.filter((scene) => (scene?.drive_file_id || scene?.source_image_checkpoint?.drive_file_id || scene?.image_file_id) && !imageCheckpointReady(scene)).length;
  const qcDeferredCount = scenes.filter((scene) => scene?.qc?.status === "deferred").length;
  const qcPassedCount = scenes.filter((scene) => scene?.qc?.status === "passed").length;
  const scriptDone = project?.script?.status === "approved";
  const characters = Array.isArray(production.character_bible?.characters) ? production.character_bible.characters : [];
  const characterBibleDone = characters.length > 0;
  const characterAssets = production.character_assets || {};
  const characterRefsDone = characterBibleDone && (
    production.image_generation_mode === "background_only"
    || characters.every((character) => {
      const id = String(character.character_id || character.id || "");
      return Boolean(id && characterAssets[id]?.reference?.drive_file_id);
    })
  );
  const narrationDone = Boolean(project?.files?.["scripts/narration.txt"] && project?.voice?.file_id && Number(project?.voice?.duration_seconds) > 0);
  const promptsRatio = target > 0 ? Math.min(1, promptCount / target) : (production.scene_status === "ready" ? 1 : 0);
  const imagesRatio = target > 0 ? Math.min(1, imageCount / target) : 0;
  const variants = render.variants || {};
  const requiredAspects = requiredRenderAspects(project);
  const readyAspectCount = requiredAspects.filter((aspect) =>
    Boolean(variants[aspect]?.drive_file_id || variants[aspect]?.telegram_video_file_id)
  ).length;
  const outputReady = requiredAspects.length > 0 && readyAspectCount === requiredAspects.length;
  const renderStatus = String(render.status || "").toLowerCase();
  const renderStarted = ["queued", "rendering", "processing", "uploading", "awaiting_video_approval", "delivered_for_approval", "approved"].includes(renderStatus);
  const delivered = renderStatus === "delivered_for_approval" || outputReady;
  const points = (scriptDone ? 10 : 0) +
    (characterBibleDone ? 10 : 0) +
    (characterRefsDone ? 10 : 0) +
    (narrationDone ? 10 : 0) +
    25 * promptsRatio +
    15 * imagesRatio +
    (renderStarted ? 5 : 0) +
    (requiredAspects.length ? 5 * readyAspectCount / requiredAspects.length : 0) +
    (delivered ? 10 : 0);
  const percent = Math.max(0, Math.min(100, Math.floor(points)));
  const mark = (done) => done ? "✅" : "⏳";
  const lines = [
    mark(scriptDone) + " Script approval",
    mark(characterBibleDone) + " Character design",
    mark(characterRefsDone) + (production.image_generation_mode === "background_only" ? " Character reference generation skipped (background-only)" : " Character references"),
    mark(narrationDone) + " Narration",
    (promptsRatio >= 1 ? "✅" : promptsRatio > 0 ? "🔄" : "⏳") + " Scene prompts — " + promptCount + (target ? "/" + target : ""),
    (imagesRatio >= 1 ? "✅" : imagesRatio > 0 ? "🔄" : "⏳") + " Scene images structurally saved — " + imageCount + (target ? "/" + target : ""),
    "Visual QC — passed: " + qcPassedCount + ", deferred: " + qcDeferredCount + ", pending: " + qcPendingCount
      + " | Private Drive: " + driveImageCount + ", Telegram: " + telegramImageCount,
    mark(renderStarted) + " Video rendering (" + requiredAspects.join(", ") + ")",
    mark(delivered) + " Final MP4 delivery — " + readyAspectCount + "/" + requiredAspects.length + " required output(s)"
  ];
  return { percent, lines };
}

async function sendAccessNotice(env, chatId, userId, prefix = "") {
  const access = await ensureUserAccess(env, userId);
  if (canUseBot(access)) {
    await beginWizard(env, chatId, userId);
    return;
  }
  const status = (value) => value === "verified" ? "Verified" : "Pending";
  const message = [
    prefix,
    "WELCOME TO UNTRACED",
    "Before using the Creator Bot, follow our Instagram and subscribe to our YouTube channel.",
    "Instagram: " + status(access?.instagram_status),
    "YouTube: " + status(access?.youtube_status),
    "If both checks are verified by the trusted verification service, access is approved automatically.",
    "If verification stays pending, you can choose Request Admin Approval. No request is sent to the Admin unless you tap that button.",
    "A self-declared confirmation is not treated as verified."
  ].filter(Boolean).join("\n");
  await sendText(env, chatId, message, {
    inline_keyboard: [
      [{ text: "Follow Instagram", url: SOCIAL_LINKS.instagram }],
      [{ text: "Subscribe on YouTube", url: SOCIAL_LINKS.youtube }],
      [{ text: "Verify YouTube Subscription", callback_data: "access:youtube" }],
      [{ text: "Request Admin Approval", callback_data: "access:request" }]
    ]
  });
}

async function submitAdminApprovalRequest(env, chatId, user) {
  const result = await requestAdminApproval(env, user);
  const adminId = adminUserId(env);
  if (result.created && adminId) {
    const username = user.username ? "@" + user.username : (user.first_name || "Telegram user");
    await sendText(env, adminId,
      "UNTRACED ADMIN APPROVAL REQUEST\nUser: " + username +
      "\nTelegram ID: " + user.id +
      "\nRequested at: " + result.request.created_at +
      "\nReview with /approve " + user.id + " or /reject " + user.id + "."
    );
  }
  await sendText(env, chatId, result.created
    ? "Your Admin approval request has been sent. Your access remains pending until the Admin reviews it."
    : "Your Admin approval request is already pending. Please wait for the review.");
}

async function handleAdminAccessCommand(env, chatId, text, command) {
  if (command === "/requests") {
    const requests = await listPendingAdminRequests(env);
    if (!requests.length) {
      await sendText(env, chatId, "No user-requested approvals are pending.");
      return true;
    }
    const lines = requests.map((item) =>
      (item.username ? "@" + item.username : (item.first_name || "Telegram user")) +
      " | ID: " + item.user_id + " | " + item.created_at
    );
    await sendText(env, chatId, "USER-REQUESTED APPROVALS\n" + lines.join("\n") +
      "\n\nApprove: /approve USER_ID\nReject: /reject USER_ID");
    return true;
  }
  if (command === "/approve" || command === "/reject") {
    const targetId = text.split(/\s+/)[1] || "";
    // Bare /approve is reserved for the user's latest pending commentary draft.
    // Admin access approval remains available as /approve TELEGRAM_USER_ID.
    if (command === "/approve" && !targetId) return false;
    if (!/^\d+$/.test(targetId)) {
      await sendText(env, chatId, "Usage: " + command + " TELEGRAM_USER_ID");
      return true;
    }
    const decision = command === "/approve" ? "approved" : "rejected";
    const updated = await reviewAdminRequest(env, targetId, decision);
    await sendText(env, chatId, updated
      ? "User " + targetId + " access " + decision + "."
      : "No pending Admin approval request found for user " + targetId + ".");
    if (updated) {
      await sendText(env, Number(targetId), decision === "approved"
        ? "Your UNTRACED Bot access has been approved. Send /start to begin."
        : "Your UNTRACED Bot access request was rejected. You may contact the Admin if you need help.");
    }
    return true;
  }
  return false;
}

async function sendAudioFile(env, chatId, audio, filename, caption) {
  const form = new FormData();
  form.append("chat_id", String(chatId));
  form.append("caption", caption);
  form.append("audio", new Blob([audio], { type: "audio/wav" }), filename);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 180000);
  try {
    const response = await fetch(`${TELEGRAM_API}/bot${env.TELEGRAM_BOT_TOKEN}/sendAudio`, { method: "POST", body: form, signal: controller.signal });
    const body = await response.json();
    if (!response.ok || !body.ok) throw new Error(body.description || "Telegram audio upload failed");
    return body.result;
  } finally { clearTimeout(timer); }
}

async function sendPhotoFile(env, chatId, imageBytes, filename, caption) {
  const form = new FormData();
  form.append("chat_id", String(chatId));
  form.append("caption", String(caption).slice(0, 900));
  form.append("photo", new Blob([imageBytes], { type: "image/jpeg" }), filename);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 180000);
  try {
    const response = await fetch(`${TELEGRAM_API}/bot${env.TELEGRAM_BOT_TOKEN}/sendPhoto`, { method: "POST", body: form, signal: controller.signal });
    const body = await response.json();
    if (!response.ok || !body.ok) throw new Error(body.description || "Telegram image upload failed");
    const photos = body.result?.photo || [];
    if (!photos.length) throw new Error("Telegram did not return a stored image file ID.");
    return photos[photos.length - 1];
  } finally { clearTimeout(timer); }
}

async function sendJsonDocument(env, chatId, data, filename, caption) {
  const form = new FormData();
  form.append("chat_id", String(chatId));
  form.append("caption", caption);
  form.append("document", new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }), filename);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 180000);
  try {
    const response = await fetch(`${TELEGRAM_API}/bot${env.TELEGRAM_BOT_TOKEN}/sendDocument`, {
      method: "POST", body: form, signal: controller.signal
    });
    const body = await response.json();
    if (!response.ok || !body.ok) throw new Error(body.description || "Telegram document upload failed");
    return body.result;
  } finally { clearTimeout(timer); }
}

async function answerCallback(env, callbackId, text) {
  if (callbackId) await telegram(env, "answerCallbackQuery", { callback_query_id: callbackId, text: String(text).slice(0, 180) });
}
async function makeShortRef(projectId) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(projectId));
  return [...new Uint8Array(digest)].slice(0, 8).map((byte) => byte.toString(16).padStart(2, "0")).join("");
}
async function keyboard(env, projectId) {
  const ref = await makeShortRef(projectId);
  await env.DB.prepare("INSERT OR REPLACE INTO callback_refs (ref, project_id, created_at) VALUES (?, ?, ?)")
    .bind(ref, projectId, new Date().toISOString()).run();
  return { inline_keyboard: [[
    { text: "Approve script", callback_data: `approve:${ref}` },
    { text: "Regenerate", callback_data: `regen:${ref}` },
    { text: "Reject", callback_data: `reject:${ref}` }
  ]] };
}
async function generateScript(env, topic, language, minutes, durationLabel = String(minutes), researchContext = null, requestOptions = {}) {
  const evidence = researchContext ? "\n\nCURRENT INDIA TREND RESEARCH (source-linked; use as factual ground truth, do not invent additional current facts):\n" + researchContext : "";
  const generated = await generateWithFallback(env, buildScriptPrompt(topic, language, minutes, durationLabel, requestOptions) + evidence, { minWords: Math.max(250, Math.round(minutes * 135 * 0.75)) });
  const script = generated.text;
  if (script.split(/\s+/).filter(Boolean).length < Math.max(250, Math.round(minutes * 135 * 0.75))) {
    const error = new Error(`${generated.provider} returned a short script. Please try again.`);
    error.provider = generated.provider;
    error.usage = generated.usage;
    throw error;
  }
  return { script, usage: { ...generated.usage, provider: generated.provider } };
}
const projectSnapshotByObject = new WeakMap();
function cloneProjectState(value) {
  return JSON.parse(JSON.stringify(value));
}
async function getProject(env, projectId) {
  const row = await env.DB.prepare("SELECT project_json FROM projects WHERE project_id = ?").bind(projectId).first();
  if (!row?.project_json) return null;
  const project = JSON.parse(row.project_json);
  projectSnapshotByObject.set(project, cloneProjectState(project));
  return project;
}
async function saveProject(env, project) {
  const now = new Date().toISOString();
  project.updated_at = now;
  const snapshot = projectSnapshotByObject.get(project);
  if (snapshot) {
    // Apply only fields changed by this department. Split large diffs into
    // bounded D1 statements so a full 30-50 scene project cannot exceed the
    // SQLite/D1 bound-variable ceiling. Every chunk applies to the latest
    // stored JSON, preserving unrelated department checkpoints.
    const mutations = buildProjectJsonMutations(snapshot, project);
    const chunks = chunkProjectJsonMutations(mutations, 80);
    const writes = chunks.length ? chunks : [[]];
    for (const chunk of writes) {
      const { expression, bindings: mutationBindings } = buildProjectJsonUpdateExpression(chunk);
      await env.DB.prepare(`UPDATE projects SET user_id = ?, topic = ?, status = ?, updated_at = ?,
        project_json = ${expression}
        WHERE project_id = ? AND status NOT IN ('cleanup_cancelled', 'cancelled')`)
        .bind(
          String(project.owner_user_id), String(project.topic || ""), String(project.status || ""),
          now, ...mutationBindings, String(project.project_id)
        ).run();
    }
    const saved = await env.DB.prepare("SELECT status FROM projects WHERE project_id = ?")
      .bind(String(project.project_id)).first();
    if (!saved) throw new Error("Project disappeared while saving its department checkpoint.");
    if (saved.status === "cleanup_cancelled" || saved.status === "cancelled") {
      throw new Error("This project was cancelled or safely cleared; the workflow cannot write new checkpoints.");
    }
    projectSnapshotByObject.set(project, cloneProjectState(project));
    return;
  }

  const existing = await env.DB.prepare("SELECT status FROM projects WHERE project_id = ?")
    .bind(String(project.project_id)).first();
  if (existing?.status === "cleanup_cancelled") throw new Error("This project was safely cleared by Admin; the cancelled workflow cannot recreate its temporary data.");
  if (existing?.status === "cancelled") throw new Error("This project was cancelled by the user; its workflow cannot write new checkpoints.");
  await env.DB.prepare(`INSERT INTO projects (project_id, user_id, topic, status, created_at, updated_at, project_json)
    VALUES (?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(project_id) DO UPDATE SET user_id=excluded.user_id, topic=excluded.topic,
      status=excluded.status, updated_at=excluded.updated_at, project_json=excluded.project_json
    WHERE projects.status NOT IN ('cleanup_cancelled', 'cancelled')`)
    .bind(project.project_id, String(project.owner_user_id), project.topic, project.status,
      project.created_at || now, now, JSON.stringify(project)).run();
  projectSnapshotByObject.set(project, cloneProjectState(project));
}
function projectVisualQcPassed(project) {
  const scenes = project.production?.scenes || [];
  const characters = project.production?.character_bible?.characters || [];
  const packs = project.production?.character_assets || {};
  return project.images?.qc?.status === "passed"
    && scenes.length > 0 && scenes.every((scene) => scene?.drive_file_id && scene?.qc?.status === "passed")
    && characters.every((character) => {
      const id = String(character.character_id || character.id || "");
      return packs[id]?.visual_qc_report?.status === "passed"
        || packs[id]?.visual_qc_status === "passed"
        || packs[id]?.manifest?.visual_qc?.status === "passed";
    });
}
async function startPublishingMetadataReview(env, chatId, project) {
  if (project.content_mode === "reel_creator") {
    await sendText(env, chatId, "This is a generated Reel project. Its delivery is the approved 9:16 video in private Drive; YouTube publishing metadata is not used.");
    return { skipped: true, reason: "reel_creator_delivery_only" };
  }
  if (!projectVisualQcPassed(project)) {
    await sendText(env, chatId, "Publishing is still locked: the preview was rendered with visual QC deferred. Complete image and character-rig visual QC first; no upload has been started.");
    return { blocked: true, reason: "visual_qc_deferred" };
  }
  if (project.metadata?.status === "awaiting_approval" || project.metadata?.status === "approved") {
    return { skipped: true, status: project.metadata.status };
  }
  project.status = "metadata_generating";
  project.metadata = { ...(project.metadata || {}), status: "generating", started_at: new Date().toISOString() };
  await saveProject(env, project);
  const metadataPlatforms = platformMetadataForProject(project);
  await sendText(env, chatId, "UNTRACED is preparing publishing metadata for: " + metadataPlatforms.map((item) => item.label).join(", ") + ". Nothing will be published during this step.");
  try {
    const generated = await generateWithFallback(env, buildMetadataPrompt(project), {
      maxOutputTokens: 5200,
      maxRetryRounds: 3,
      maxAutoWaitMs: 60000,
      jsonMode: true
    });
    const platforms = parseMetadataPack(generated.text, project);
    project.metadata = {
      status: "awaiting_approval",
      platforms,
      generated_at: new Date().toISOString(),
      provider: generated.provider
    };
    project.status = "awaiting_metadata_approval";
    await saveProject(env, project);
    const refRow = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
    if (!refRow?.ref) throw new Error("Project review reference is missing.");
    for (const item of metadataPlatforms) {
      await sendText(env, chatId, metadataReviewText(item, platforms[item.key]), metadataReviewKeyboard(refRow.ref, item.key));
    }
    await sendText(env, chatId, "Review each selected destination separately. Use Approve or Edit copy. Metadata approval does not publish anything.");
    return { status: project.status, platforms: metadataPlatforms.length };
  } catch (error) {
    project.status = "video_approved";
    project.metadata = {
      ...(project.metadata || {}),
      status: "generation_failed",
      error: String(error?.message || error).slice(0, 500),
      failed_at: new Date().toISOString()
    };
    await saveProject(env, project);
    await sendText(env, chatId, "Metadata generation could not finish: " + String(error?.message || error).slice(0, 350) + "\nYour approved videos and project data are preserved. Send /metadata to retry.");
    return { status: project.status, error: String(error?.message || error) };
  }
}

async function handleMetadataEditText(env, chatId, userId, text) {
  const projectId = await getLatestProject(env, userId);
  const project = projectId ? await getProject(env, projectId) : null;
  const key = project?.metadata?.edit_request;
  if (!project || project.status !== "awaiting_metadata_approval" || !key || !project.metadata?.platforms?.[key]) return false;
  const value = String(text || "").trim();
  if (!value || value.startsWith("/")) return false;
  const max = key === "instagram_reels" ? 2200 : 5000;
  if (value.length > max) {
    await sendText(env, chatId, "That copy is too long. Maximum " + max + " characters. Please send a shorter version.");
    return true;
  }
  const metadata = project.metadata.platforms[key];
  metadata.caption = value;
  metadata.status = "pending";
  delete project.metadata.edit_request;
  await saveProject(env, project);
  const item = platformMetadataForProject(project).find((entry) => entry.key === key);
  const refRow = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
  await sendText(env, chatId, "Updated caption saved for " + item.label + ". Review it again below.");
  await sendText(env, chatId, metadataReviewText(item, metadata), metadataReviewKeyboard(refRow?.ref || "", key));
  return true;
}

async function setLatestProject(env, userId, projectId) {
  await env.DB.prepare(`INSERT INTO user_latest_projects (user_id, project_id, updated_at)
    VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET project_id=excluded.project_id, updated_at=excluded.updated_at`)
    .bind(String(userId), projectId, new Date().toISOString()).run();
}
export function chooseLatestProjectId(pointer, newest) {
  // A valid user_latest_projects row is an explicit selection, not a cache.
  // Newer projects must not silently override a project selected with /useproject.
  if (pointer?.project_id) return String(pointer.project_id);
  // Only fall back to the newest owned project when no valid selection exists.
  return newest?.project_id ? String(newest.project_id) : null;
}

async function getLatestProject(env, userId) {
  const ownerId = String(userId);
  let pointerProject = null;
  try {
    const pointer = await env.DB.prepare("SELECT project_id FROM user_latest_projects WHERE user_id = ?")
      .bind(ownerId).first();
    if (pointer?.project_id) {
      pointerProject = await env.DB.prepare(
        "SELECT project_id, created_at FROM projects WHERE project_id = ? AND user_id = ? AND status != 'cleanup_cancelled' AND json_extract(project_json, '$.content_mode') IS NOT 'reel_creator'"
      ).bind(String(pointer.project_id), ownerId).first();
    }
  } catch (error) {
    console.warn("Latest-project pointer lookup failed; checking owned projects", error);
  }
  // An explicit, valid project selection takes precedence. The newest owned project is only a fallback.
  const newest = await env.DB.prepare(
    "SELECT project_id, created_at FROM projects WHERE user_id = ? AND status != 'cleanup_cancelled' AND json_extract(project_json, '$.content_mode') IS NOT 'reel_creator' ORDER BY created_at DESC, updated_at DESC LIMIT 1"
  ).bind(ownerId).first();
  const selected = chooseLatestProjectId(pointerProject, newest);
  if (selected && selected !== String(pointerProject?.project_id || "")) {
    try {
      await env.DB.prepare(
        "INSERT INTO user_latest_projects (user_id, project_id, updated_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET project_id=excluded.project_id, updated_at=excluded.updated_at"
      ).bind(ownerId, selected, new Date().toISOString()).run();
    } catch (error) {
      console.warn("Could not repair stale latest-project pointer", error);
    }
  }
  return selected;
}

export function canReviewScript(project) {
  return project?.status === "script_awaiting_approval" && project?.script?.status === "awaiting_approval";
}

export function resetDerivedProductionForScript(project, script) {
  project.files = { "scripts/narration.txt": String(script || "") };
  project.production = {};
  project.voice = null;
  project.flow = null;
  project.images = {};
  project.render = null;
  project.metadata = null;
  return project;
}

export function cancelProjectForScriptRejection(project, userId, at = new Date().toISOString()) {
  project.script = { ...(project.script || {}), status: "rejected", rejected_at: at };
  project.status = "cancelled";
  project.cancelled_at = at;
  project.cancelled_by = String(userId);
  project.cancellation_reason = "script_rejected";
  if (project.series?.enabled) project.series.status = "cancelled";
  if (project.production) project.production.status = "cancelled";
  if (project.trend_radar) {
    project.trend_radar.script_status = "rejected";
    project.trend_radar.editorial_status = "rejected";
    project.trend_radar.production_queued = false;
    project.trend_radar.reviewed_at = at;
  }
  return project;
}

async function createOrUpdateScript(env, chatId, userId, requestText, existingProject = null, distribution = null, trendMetadata = null) {
  if (!existingProject && env.DB) {
    const activeRow = await env.DB.prepare("SELECT project_id, topic, status, project_json FROM projects WHERE user_id = ? AND status NOT IN ('video_approved','awaiting_metadata_approval','metadata_approved','published','completed','cancelled','cleanup_cancelled') ORDER BY updated_at DESC LIMIT 1")
      .bind(String(userId)).first();
    if (activeRow) {
      let activeProject = { project_id: activeRow.project_id, topic: activeRow.topic, status: activeRow.status };
      try { if (activeRow.project_json) activeProject = JSON.parse(activeRow.project_json); } catch {}
      const block = describeActiveProject(activeProject);
      if (block) { await sendText(env, chatId, block.message); return { blocked: true, project_id: block.project_id, status: block.status }; }
    }
  }
  const request = parseStoryRequest(requestText);
  if (existingProject?.series?.enabled) {
    const currentPart = Number(existingProject.series.current_part || 1);
    request.seriesRequested = currentPart === 1;
    request.seriesPartNumber = currentPart;
    request.partCount = Number(existingProject.series.total_parts || 2);
    const rootId = String(existingProject.series.series_id || existingProject.series_root_project_id || existingProject.project_id);
    const rootProject = await getProject(env, rootId);
    const previousPart = rootProject?.series?.parts?.find((part) => Number(part.part_number) === currentPart - 1);
    const previousProject = previousPart?.completed_project_id ? await getProject(env, previousPart.completed_project_id) : null;
    const previousScript = String(previousProject?.files?.["scripts/narration.txt"] || "");
    request.seriesContinuityContext = [
      "Continue connected series Part " + currentPart + " of " + request.partCount + ".",
      "Previous approved part ending: " + previousScript.slice(-3200),
      "Established characters: " + JSON.stringify(previousProject?.production?.character_bible?.characters || [])
    ].join("\n");
    request.brief = String(request.brief || request.topic) + " Regenerate only the current connected series installment, preserving continuity.";
  }
  const { topic, brief, language, minutes, durationLabel, seriesRequested, partCount, autoInterpreted } = request;
  const currentSeriesPart = Number(request.seriesPartNumber || 1);
  const formatSummary = existingProject?.series?.enabled
    ? "Connected series Part " + currentSeriesPart + " of " + Number(existingProject.series.total_parts || partCount)
    : seriesRequested ? `Connected ${partCount}-part series (creating Part 1 first)` : "Complete standalone story";
  await sendText(env, chatId, `UNTRACED understood your request.\nTopic: ${topic}\nLanguage: ${language}\nFormat: ${formatSummary}\nDuration: ${durationLabel} minutes\n${autoInterpreted ? "I interpreted your message and selected the format automatically." : "Using your explicit format settings."}\n\nWriting the script now...`);
  const project = existingProject || createProjectManifest(topic);
  project.owner_user_id = String(userId);
  if (!existingProject) {
    project.content_mode = "story_long_form";
    project.output_profile = { kind: "youtube_long_video", aspect_ratio: "16:9", target: "youtube", required_aspects: ["16:9"], derived_short_outputs: false };
  }
  if (!existingProject) {
    const lock = await claimStudioProjectLock(env.DB, "story", project.project_id, userId);
    if (!lock.acquired) {
      const active = lock.active || {};
      await sendText(env, chatId, "⏳ UNTRACED PROJECT LOCK\nThis project ID is already active or owned by another user.\nProject: " + String(active.project_id || project.project_id) + "\nStatus: " + String(active.status || "in progress") + "\nNo duplicate project was started.");
      return { blocked: true, project_id: active.project_id || null, status: active.status || "active" };
    }
  }
  const requestId = crypto.randomUUID();
  let generated;
  try {
    const generationEnv = trendMetadata ? { ...env, AI_PROVIDER_ORDER: "gemini,groq,cloudflare" } : env;
    generated = await generateScript(generationEnv, topic, language, minutes, durationLabel, trendMetadata?.research_context || null, request);
    await recordUsage(env, { request_id: requestId, user_id: userId, project_id: project.project_id, model: generated.usage.model, status: "success", ...generated.usage });
  } catch (error) {
    await recordUsage(env, { request_id: requestId, user_id: userId, project_id: project.project_id, model: error?.usage?.model || error?.provider || "provider_rotation", status: "failed", ...error?.usage, error_code: error?.httpStatus || "generation_error" });
    if (!existingProject) await releaseStudioProjectLock(env.DB, project.project_id);
    throw error;
  }
  const script = generated.script;
  const previousScriptVersion = String(existingProject?.script?.version || "");
  const scriptVersion = await createScriptVersion(script);
  project.script = {
    file: "scripts/narration.txt", language, target_minutes: minutes, target_duration: durationLabel,
    request_brief: brief, request_interpreted_automatically: autoInterpreted,
    word_count: script.split(/\s+/).filter(Boolean).length, status: "awaiting_approval",
    usage: generated.usage, generation_request_id: requestId, version: scriptVersion,
    revision: Math.max(1, Number(existingProject?.script?.revision || 0) + 1),
    replaced_version: previousScriptVersion || null, generated_at: new Date().toISOString()
  };
  if (existingProject) {
    // A new script is a new source-of-truth version. Never reuse scene, voice,
    // image, animation, QC or render outputs generated from the previous text.
    resetDerivedProductionForScript(project, script);
    project.distribution_plan = existingProject.distribution_plan || project.distribution_plan || null;
  }
  if (existingProject?.series?.enabled) {
    project.series = JSON.parse(JSON.stringify(existingProject.series));
    const partIndex = currentSeriesPart - 1;
    if (project.series.parts?.[partIndex]) {
      project.series.parts[partIndex] = {
        ...project.series.parts[partIndex], status: "in_progress",
        script_status: "awaiting_approval", script_version: scriptVersion,
        regenerated_at: new Date().toISOString()
      };
    }
  } else if (!existingProject) {
    project.series = seriesRequested ? {
      enabled: true, series_id: project.project_id, total_parts: partCount, current_part: 1,
      status: "part_1_script_ready", continuity_required: true,
      parts: Array.from({ length: partCount }, (_, index) => {
        const part = buildSeriesPartRecord({ seriesId: project.project_id, partNumber: index + 1, totalParts: partCount, topic, language, duration: durationLabel });
        return index === 0 ? { ...part, status: "in_progress", script_status: "awaiting_approval" } : part;
      })
    } : { enabled: false, total_parts: 1, current_part: 1 };
  }
  project.files = { ...(project.files || {}), "scripts/narration.txt": script };
  if (trendMetadata) {
    const { research_context, ...savedTrend } = trendMetadata;
    project.trend_radar = { ...savedTrend, script_status: "awaiting_approval", editorial_status: "awaiting_script_approval", production_queued: false };
  }
  if (distribution) project.distribution_plan = { ...distribution };
  project.content_mode = "story_long_form";
  project.output_profile = {
    kind: "youtube_long_video", aspect_ratio: "16:9", target: "youtube_long_video",
    required_aspects: ["16:9"], derived_short_outputs: false
  };
  project.distribution_plan = {
    primary_platform: "youtube", brand: "UNTRACED", publish_mode: "youtube_long_only",
    publish_targets: ["youtube"],
    outputs: { youtube_long_video: true, youtube_shorts: false, instagram_reels: false, facebook_reels: false },
    cta_rules: { youtube: "Like, Subscribe, and turn on notifications" },
    note: "Story Studio creates YouTube Long only. Create vertical short-form videos separately in Reels Studio."
  };
  project.status = "script_awaiting_approval";
  await saveProject(env, project);
  await setLatestProject(env, userId, project.project_id);
  await sendText(env, chatId,
    `UNTRACED SCRIPT READY\nTopic: ${topic}\nLanguage: ${language}\nTarget: ${durationLabel} minutes\nWords: ${project.script.word_count}\nProject: ${project.project_id}\n\n${script}`,
    await keyboard(env, project.project_id)
  );
}

async function approvedProjectContext(env, update) {
  const callback = update?.callback_query;
  const [action, ref, variant, revisionToken] = String(callback?.data || "").split(":");
  if (action !== "approve" || !ref) return null;
  const row = await env.DB.prepare("SELECT project_id FROM callback_refs WHERE ref = ?").bind(ref).first();
  if (!row?.project_id) return null;
  const project = await getProject(env, row.project_id);
  if (!project || project.status === "cancelled" || String(project.owner_user_id || "") !== String(callback?.from?.id || "")) return null;
  // Story specialist stages must never consume a Reel Creator project, even if
  // an old/duplicate approval callback or recovery event is delivered.
  if (project.content_mode === "reel_creator") return null;
  const rejectedImageRecovery = Boolean(update?.auto_image_resume) &&
    project.status === "video_rejected" &&
    project.render?.feedback_request?.status !== "awaiting_text";
  const managerRenderRecovery = isEligibleForAutoRenderRecovery(project, update);
  const resumableStatuses = ["script_approved", "production_pack_generating", "production_pack_failed", "production_pack_ready", "character_ready", "scene_generating", "voice_generating", "voice_failed", "voice_ready", "flow_assets_pending", "images_generating", "images_ready"];
  if (project.script?.status !== "approved" ||
      (!resumableStatuses.includes(project.status) && !rejectedImageRecovery && !managerRenderRecovery)) return null;
  return { project, chatId: Number(callback?.message?.chat?.id || callback?.from?.id || 0) };
}

export function hasCompletedNarration(project) {
  return project?.voice?.status === "ready" &&
    Number(project.voice.duration_seconds) > 0 &&
    Boolean(project.voice.file_id);
}

export function hasCompleteScenePrompts(project) {
  const scenes = Array.isArray(project?.production?.scenes) ? project.production.scenes : [];
  const target = Number(project?.production?.target_scene_count || 0);
  if (!Number.isInteger(target) || target < 1 || scenes.length < target) return false;
  const saved = new Set(scenes.filter((scene) => scene?.image_prompt).map((scene) => Number(scene.scene)));
  return Array.from({ length: target }, (_, index) => index + 1).every((sceneNo) => saved.has(sceneNo));
}

export async function generateApprovedCharacterStage(env, update) {
  const context = await approvedProjectContext(env, update);
  if (!context) return { skipped: true, reason: "approved project not found" };
  const { project } = context;
  const approvedScript = project.files?.["scripts/narration.txt"];
  const scriptVersion = await createScriptVersion(approvedScript);
  const savedCharacter = await getDepartmentCheckpoint(env.DB, {
    projectId: project.project_id, scriptVersion, department: "character", taskKey: "character-bible"
  });
  if (!Array.isArray(project.production?.character_bible?.characters) && savedCharacter?.status === "ready" &&
      Array.isArray(savedCharacter.payload?.character_bible?.characters)) {
    const restoredBible = savedCharacter.payload.character_bible;
    const restoredExtraction = savedCharacter.payload.scene_extraction || {
      status: "ready", source: "approved_script",
      scenes: extractScriptScenes(approvedScript, estimateSceneCount(approvedScript, 7, 135, project.voice?.duration_seconds))
        .map((scene, index) => ({ scene: index + 1, heading: String(scene.heading || ("Scene " + (index + 1))), text: String(scene.text || ""), extraction_method: String(scene.extraction_method || "deterministic_narration_beats") }))
    };
    project.production = {
      ...(project.production || {}),
      character_bible: restoredBible,
      narrator_only: restoredBible.characters.length === 0,
      content_mode: restoredBible.characters.length === 0 ? "documentary" : "character_story",
      scene_extraction: restoredExtraction,
      story_blueprint: savedCharacter.payload.story_blueprint || buildStoryProductionBlueprint({
        topic: project.topic, script: approvedScript, sceneExtraction: restoredExtraction, characterBible: restoredBible
      }),
      target_scene_count: Number(savedCharacter.payload.target_scene_count || restoredExtraction.scenes?.length || 0),
      character_status: "ready"
    };
    project.status = "character_ready";
    await saveProject(env, project);
  }
  if (Array.isArray(project.production?.character_bible?.characters)) {
    if (!savedCharacter || savedCharacter.status !== "ready") {
      await saveDepartmentCheckpoint(env.DB, {
        projectId: project.project_id, scriptVersion, department: "character", taskKey: "character-bible",
        status: "ready",
        payload: {
          character_bible: project.production.character_bible,
          story_blueprint: project.production.story_blueprint || null,
          scene_extraction: project.production.scene_extraction || null,
          target_scene_count: project.production.target_scene_count || null
        }
      });
    }
    // Reuse the saved Character Bible, but make sure the explicit story-first
    // blueprint checkpoint exists before references/rigs or scene prompts proceed.
    if (project.production?.story_blueprint?.status !== "ready") {
      const script = project.files?.["scripts/narration.txt"];
      const estimated = estimateSceneCount(script, 7, 135, project.voice?.duration_seconds);
      const extracted = project.production?.scene_extraction?.status === "ready"
        ? project.production.scene_extraction
        : {
            status: "ready",
            source: "approved_script",
            scenes: extractScriptScenes(script, estimated).map((scene, index) => ({
              scene: index + 1,
              heading: String(scene.heading || ("Scene " + (index + 1))),
              text: String(scene.text || ""),
              extraction_method: String(scene.extraction_method || "deterministic_narration_beats")
            }))
          };
      project.production = {
        ...(project.production || {}),
        scene_extraction: extracted,
        story_blueprint: buildStoryProductionBlueprint({
          topic: project.topic,
          script,
          sceneExtraction: extracted,
          characterBible: project.production.character_bible
        }),
        narrator_only: project.production.character_bible.characters.length === 0,
        content_mode: project.production.character_bible.characters.length === 0 ? "documentary" : "character_story"
      };
      await saveProject(env, project);
    }
    // Do not return the stale project status (often images_generating), or the
    // Master Agent will stop here.
    return {
      skipped: true,
      status: "ready",
      project_status: project.status,
      narrator_only: project.production.character_bible.characters.length === 0,
      characters: project.production.character_bible.characters.length,
      reason: "saved Character Bible and Story Blueprint reused"
    };
  }
  project.status = "production_pack_generating";
  project.production = { ...(project.production || {}), status: "character_generating", character_status: "generating", started_at: project.production?.started_at || new Date().toISOString() };
  await saveProject(env, project);
  await updateProductionProgress(env, update, "🧑‍🎨 Character Agent: locking character identities and visual style…");
  const updated = await generateProductionPack(env, project, (message) => updateProductionProgress(env, update, "🧑‍🎨 " + message), { stage: "character" });
  await saveProject(env, updated);
  await saveDepartmentCheckpoint(env.DB, {
    projectId: updated.project_id, scriptVersion, department: "character", taskKey: "character-bible",
    status: "ready",
    payload: {
      character_bible: updated.production?.character_bible,
      story_blueprint: updated.production?.story_blueprint || null,
      scene_extraction: updated.production?.scene_extraction || null,
      target_scene_count: updated.production?.target_scene_count || null
    }
  });
  return {
    status: updated.status,
    characters: updated.production?.character_bible?.characters?.length || 0,
    narrator_only: updated.production?.narrator_only === true,
    content_mode: updated.production?.content_mode || "character_story"
  };
}

export async function generateApprovedCharacterReferencesStage(env, update, step) {
  if (!step || typeof step.do !== "function") {
    throw new Error("Character Reference Agent requires Durable Workflow checkpoints.");
  }
  const context = await approvedProjectContext(env, update);
  if (!context) return { skipped: true, reason: "approved project not found" };
  const { project } = context;
  const scriptVersion = await createScriptVersion(project.files?.["scripts/narration.txt"]);
  const savedReferences = await getDepartmentCheckpoint(env.DB, {
    projectId: project.project_id, scriptVersion, department: "character_references", taskKey: "canonical-references"
  });
  const projectReferencesReady = project.production?.character_references?.status === "ready";
  if (savedReferences && ["queued", "generating", "ready", "paused_daily_neuron_limit"].includes(savedReferences.status) &&
      savedReferences.payload?.character_references && (!projectReferencesReady || savedReferences.status === "ready")) {
    project.production = {
      ...(project.production || {}),
      character_references: savedReferences.payload.character_references,
      character_assets: savedReferences.payload.character_assets || project.production?.character_assets || {}
    };
    await saveProject(env, project);
  }
  const bible = project.production?.character_bible;
  const characters = Array.isArray(bible?.characters) ? bible.characters : [];
  if (!characters.length) throw new Error("Canonical references require a saved non-empty Character Bible.");
  if (project.production?.image_generation_mode !== "full_scene") {
    const flowImportOnly = project.production?.image_generation_mode === "flow_import_only";
    if (!flowImportOnly) project.production.image_generation_mode = "background_only";

    project.production.character_references = {
      ...(project.production.character_references || {}),
      status: "ready",
      mode: flowImportOnly ? "not_required_flow_import" : "not_required_background_only",
      skipped: true,
      character_count: characters.length,
      completed_at: new Date().toISOString(),
      reason: flowImportOnly
        ? "Google Flow supplies the scene images; no character references are sent to the image model."
        : "Image Agent generates environment backgrounds only; verified private rig packs are reused at render."
    };
    await saveProject(env, project);
    await saveDepartmentCheckpoint(env.DB, {
      projectId: project.project_id, scriptVersion, department: "character_references", taskKey: "canonical-references",
      status: "ready",
      payload: {
        character_references: project.production.character_references,
        character_assets: project.production.character_assets || {}
      }
    });
    // Character rigs are authored at Character Bible time, before scene images.
    // The asset worker first resolves same-owner private Drive packs, then uses
    // the CPU anatomy engine for missing packs; it never calls an image provider.
    const rigGeneration = project.production.character_asset_generation || {};
    if (!["ready", "queued", "generating", "in_progress"].includes(String(rigGeneration.status || ""))) {
      if (!env.DB) throw new Error("Project database is required to queue early CPU character rigs.");
      const driveConnection = await env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?")
        .bind(String(project.owner_user_id)).first();
      if (!driveConnection) {
        throw new Error("Private Google Drive must be connected before reusable character rigs can be saved. Use /connectdrive.");
      }
      const githubToken = String(env.GITHUB_ACTIONS_TOKEN || "");
      if (!githubToken) throw new Error("GITHUB_ACTIONS_TOKEN with Actions: write permission is required for CPU rig checkpointing.");
      const repository = String(env.GITHUB_REPOSITORY || "pratikpha202-del/untraced-ai-clipper");
      const workflowRef = String(env.GITHUB_WORKFLOW_REF || "main");
      const queuedAt = new Date().toISOString();
      const compactProject = {
        project_id: project.project_id,
        owner_user_id: project.owner_user_id,
        script: { status: "approved" },
        production: {
          character_bible: bible,
          character_assets: project.production.character_assets || {},
          character_asset_generation: {
            status: "queued", character_count: characters.length,
            provider: "owned_cpu_anatomy_engine", storage: "private_google_drive"
          },
          scenes: []
        }
      };
      const payloadJson = JSON.stringify({ project: compactProject });
      if (payloadJson.length > 60000) throw new Error("CPU character rig payload exceeds the GitHub Actions dispatch limit.");
      project.production.character_asset_generation = {
        ...rigGeneration,
        status: "queued",
        queued_at: queuedAt,
        character_count: characters.length,
        provider: "owned_cpu_anatomy_engine",
        storage: "private_google_drive",
        paid_services_allowed: false,
        image_provider_calls: 0,
        created_at_character_bible: true
      };
      project.production.status = "character_assets_queued";
      project.updated_at = queuedAt;
      const claimed = await env.DB.prepare(
        "UPDATE projects SET updated_at = ?, project_json = ? WHERE project_id = ? " +
        "AND COALESCE(json_extract(project_json, '$.production.character_asset_generation.status'), '') " +
        "NOT IN ('queued', 'generating', 'in_progress', 'ready') RETURNING project_id"
      ).bind(queuedAt, JSON.stringify(project), project.project_id).first();
      if (claimed?.project_id) {
        const response = await fetch("https://api.github.com/repos/" + repository + "/actions/workflows/untraced-character-assets.yml/dispatches", {
          method: "POST",
          headers: {
            "accept": "application/vnd.github+json",
            "authorization": "Bearer " + githubToken,
            "x-github-api-version": "2022-11-28",
            "content-type": "application/json",
            "user-agent": "UNTRACED-Cloudflare-Worker"
          },
          body: JSON.stringify({ ref: workflowRef, inputs: { project_id: project.project_id, payload: payloadJson } })
        });
        if (!response.ok) {
          const detail = await response.text();
          project.production.character_asset_generation = {
            ...project.production.character_asset_generation,
            status: "failed", retryable: true,
            last_error: ("CPU rig workflow dispatch failed (" + response.status + "): " + detail).slice(0, 500)
          };
          await saveProject(env, project);
          throw new Error(project.production.character_asset_generation.last_error);
        }
        await updateProductionProgress(env, update,
          "🧩 Character Bible तयार होताच rig workflow queue केला: आधी Private Drive मधील matching rigs reuse, missing rigs आपल्या CPU 2D anatomy engine मधून तयार. Scene images सुरू होण्याची वाट पाहणार नाही; Cloudflare image quota वापरणार नाही.");
      }
    }
    await updateProductionProgress(env, update, flowImportOnly
      ? "✅ Character Reference Agent skipped: Google Flow import mode does not need generated character references."
      : "✅ Character Reference Agent skipped: Image Agent फक्त environment backgrounds तयार करेल. Character Bible तयार होताच Private Drive rigs reuse होतील किंवा CPU 2D engine missing rigs तयार करेल.");
    return { status: "ready", skipped: true, mode: flowImportOnly ? "flow_import_only" : "background_only", character_count: characters.length };
  }
  if (project.production?.story_blueprint?.status !== "ready") {
    throw new Error("Character references and 2D rigs are blocked until the approved-script Story Blueprint checkpoint is ready.");
  }
  if (project.production?.character_references?.status === "ready") {
    if (!savedReferences || savedReferences.status !== "ready") {
      await saveDepartmentCheckpoint(env.DB, {
        projectId: project.project_id, scriptVersion, department: "character_references", taskKey: "canonical-references",
        status: "ready",
        payload: {
          character_references: project.production.character_references,
          character_assets: project.production.character_assets || {}
        }
      });
    }
    return { skipped: true, status: "ready", character_count: characters.length };
  }
  if (!env.DB) throw new Error("Project database is required for reference-stage checkpoint polling.");
  const githubToken = String(env.GITHUB_ACTIONS_TOKEN || "");
  const repository = String(env.GITHUB_REPOSITORY || "pratikpha202-del/untraced-ai-clipper");
  const workflowRef = String(env.GITHUB_WORKFLOW_REF || "main");
  if (!githubToken) throw new Error("GITHUB_ACTIONS_TOKEN with Actions: write permission is required.");
  const driveConnection = await env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?")
    .bind(String(project.owner_user_id)).first();
  if (!driveConnection) {
    throw new Error("Private Google Drive must be connected before canonical character references are generated. Use /connectdrive.");
  }

  const status = String(project.production?.character_references?.status || "");
  if (status === "paused_daily_neuron_limit") {
    const pausedAt = String(project.production?.character_references?.paused_at || "");
    const pausedDay = pausedAt ? new Date(pausedAt).toISOString().slice(0, 10) : new Date().toISOString().slice(0, 10);
    if (pausedDay === new Date().toISOString().slice(0, 10)) {
      throw new Error("Canonical character references are paused until the next UTC daily Neuron reset. Retry after reset; no paid fallback.");
    }
  }
  if (!["queued", "generating"].includes(status)) {
    project.production.character_asset_generation = {
      ...(project.production.character_asset_generation || {}),
      status: project.production.character_asset_generation?.status === "ready" ? "ready" : "queued",
      queued_at: project.production.character_asset_generation?.queued_at || new Date().toISOString(),
      character_count: characters.length,
      provider: "owned_cpu_anatomy_engine",
      storage: "private_google_drive",
      paid_services_allowed: false,
      image_provider_calls: 0,
      created_at_character_bible: true
    };
    const compactProject = {
      project_id: project.project_id,
      owner_user_id: project.owner_user_id,
      script: { status: "approved" },
      production: {
        character_bible: bible,
        character_assets: project.production?.character_assets || {},
        character_asset_generation: project.production.character_asset_generation,
        scenes: []
      }
    };
    const payloadJson = JSON.stringify({ project: compactProject });
    if (payloadJson.length > 60000) throw new Error("Character reference payload exceeds the GitHub Actions dispatch limit.");
    project.production.character_references = {
      ...(project.production.character_references || {}),
      status: "queued",
      queued_at: new Date().toISOString(),
      character_count: characters.length,
      storage: "private_google_drive",
      rig_parts_generated: 0,
      paid_services_allowed: false
    };
    await saveProject(env, project);
    await saveDepartmentCheckpoint(env.DB, {
      projectId: project.project_id, scriptVersion, department: "character_references", taskKey: "canonical-references",
      status: "queued",
      payload: {
        character_references: project.production.character_references,
        character_assets: project.production.character_assets || {}
      }
    });
    const response = await fetch("https://api.github.com/repos/" + repository + "/actions/workflows/untraced-character-references.yml/dispatches", {
      method: "POST",
      headers: {
        "accept": "application/vnd.github+json",
        "authorization": "Bearer " + githubToken,
        "x-github-api-version": "2022-11-28",
        "content-type": "application/json",
        "user-agent": "UNTRACED-Cloudflare-Worker"
      },
      body: JSON.stringify({ ref: workflowRef, inputs: { project_id: project.project_id, payload: payloadJson } })
    });
    if (!response.ok) {
      const detail = await response.text();
      project.production.character_references.status = "failed";
      project.production.character_references.last_error = ("GitHub Actions dispatch failed (" + response.status + "): " + detail).slice(0, 500);
      project.production.character_references.retryable = true;
      await saveProject(env, project);
      throw new Error(project.production.character_references.last_error);
    }
    await updateProductionProgress(env, update,
      "🧑‍🎨 Character Reference Agent queued: generating one canonical 2D anime reference per character and checkpointing each to private Drive. Rig parts wait until scene-image QC.");
  }

  for (let attempt = 1; attempt <= 180; attempt += 1) {
    const state = await step.do("character-reference-status-" + attempt, {
      retries: { limit: 1, delay: "5 seconds", backoff: "exponential" },
      timeout: "30 seconds"
    }, async () => {
      await new Promise((resolve) => setTimeout(resolve, 15000));
      const row = await env.DB.prepare("SELECT project_json FROM projects WHERE project_id = ?").bind(project.project_id).first();
      if (!row?.project_json) throw new Error("Project disappeared while waiting for canonical references.");
      const latest = JSON.parse(row.project_json);
      return {
        status: String(latest.production?.character_references?.status || "unknown"),
        count: Number(latest.production?.character_references?.character_count || 0),
        error: String(latest.production?.character_references?.last_error || "")
      };
    });
    if (state.status === "ready" && state.count === characters.length) {
      const latestRow = await env.DB.prepare("SELECT project_json FROM projects WHERE project_id = ?").bind(project.project_id).first();
      if (!latestRow?.project_json) throw new Error("Project disappeared after canonical references were checkpointed.");
      const latestProject = JSON.parse(latestRow.project_json);
      await saveDepartmentCheckpoint(env.DB, {
        projectId: project.project_id, scriptVersion, department: "character_references", taskKey: "canonical-references",
        status: "ready",
        payload: {
          character_references: latestProject.production?.character_references || { status: "ready", character_count: state.count },
          character_assets: latestProject.production?.character_assets || {}
        }
      });
      await updateProductionProgress(env, update, "✅ Canonical character references saved and verified in private Drive (" + state.count + "/" + characters.length + "). Scene Agent can start.");
      return { status: "ready", character_count: state.count };
    }
    if (state.status === "failed") throw new Error("Canonical character reference stage failed: " + state.error);
    if (state.status === "paused_daily_neuron_limit") {
      throw new Error("Canonical character reference generation paused at the free daily Neuron limit. Retry after the provider's next daily reset; no paid fallback was used.");
    }
  }
  throw new Error("Canonical character references did not complete within 45 minutes. Saved Drive checkpoints are preserved; retry is safe.");
}

export async function generateApprovedSceneStage(env, update, step) {
  if (!step || typeof step.do !== "function") {
    throw new Error("Scene Agent requires the Durable Workflow step runner; uncheckpointed scene generation is disabled.");
  }
  let context = await approvedProjectContext(env, update);
  if (!context) return { skipped: true, reason: "approved project not found" };
  let project = context.project;
  if (!Array.isArray(project.production?.character_bible?.characters)) {
    throw new Error("Scene Agent cannot start before the Character Agent checkpoint is saved.");
  }
  if (project.production?.story_blueprint?.status !== "ready") {
    throw new Error("Scene Agent cannot start before the approved-script Story Blueprint checkpoint is ready.");
  }
  // Scene prompts need the Character Bible and Story Blueprint, not completed rig files.
  // Let prompt authoring overlap with CPU rig generation; image generation keeps its own rig-ready gate.
  const script = project.files?.["scripts/narration.txt"];
  const scriptVersion = await createScriptVersion(script);
  const target = Number(project.production?.target_scene_count || estimateSceneCount(script, 7, 135, project.voice?.duration_seconds));
  const departmentScenes = await listDepartmentCheckpoints(env.DB, {
    projectId: project.project_id, scriptVersion, department: "scene"
  });
  if (departmentScenes.length) {
    const mergedScenes = new Map((project.production?.scenes || []).map((scene) => [Number(scene.scene), scene]));
    let recoveredChanged = false;
    for (const checkpoint of departmentScenes) {
      const scene = checkpoint.payload?.scene;
      const sceneNo = Number(scene?.scene);
      if (checkpoint.status === "ready" && Number.isInteger(sceneNo) && sceneNo >= 1 &&
          sceneNo <= target && scene?.image_prompt) {
        const existing = mergedScenes.get(sceneNo);
        if (!existing?.image_prompt || existing.image_prompt !== scene.image_prompt) recoveredChanged = true;
        mergedScenes.set(sceneNo, scene);
      }
    }
    if (recoveredChanged) {
      project.production = {
        ...(project.production || {}),
        scenes: [...mergedScenes.values()].sort((a, b) => Number(a.scene) - Number(b.scene)),
        scene_count: mergedScenes.size,
        target_scene_count: target,
        scene_status: "generating",
        status: "generating"
      };
      await saveProject(env, project);
    }
  }
  if (project.production?.scene_status === "ready" && target > 0 && hasCompleteScenePrompts({ production: { ...(project.production || {}), target_scene_count: target } })) {
    return { skipped: true, scenes: project.production.scenes.length, reason: "saved scene prompts reused" };
  }

  project.status = "scene_generating";
  project.production = { ...(project.production || {}), status: "generating", scene_status: "generating", target_scene_count: target };
  await saveProject(env, project);
  // Process four-scene groups with two concurrent, individually checkpointed
  // workers. Each scene keeps its own durable claim/retry boundary, while two
  // provider calls can progress at once and the workflow yields after each group.
  // Keep concurrency conservative on free-tier provider quotas and Worker CPU.
  const sceneGroupSize = 4;
  const configuredSceneWorkers = Number(env.UNTRACED_SCENE_WORKERS || 2);
  const sceneWorkerCount = Math.max(1, Math.min(2, Number.isFinite(configuredSceneWorkers)
    ? Math.floor(configuredSceneWorkers) : 2));
  await updateProductionProgress(env, update, "🎬 Scene Agent: four-scene batches • " + sceneWorkerCount + " parallel workers • each scene saved in its own durable checkpoint.");
  const recoverySuffix = update?.scene_recovery_nonce
    ? "-recovery-" + String(update.scene_recovery_nonce).replace(/[^A-Za-z0-9_-]/g, "").slice(-24)
    : "";

  while (true) {
    context = await approvedProjectContext(env, update);
    if (!context) throw new Error("Approved project disappeared while Scene Agent was checkpointing.");
    project = context.project;
    const saved = new Set((project.production?.scenes || [])
      .filter((scene) => scene?.image_prompt)
      .map((scene) => Number(scene.scene)));
    const firstMissing = Array.from({ length: target }, (_, index) => index + 1).find((sceneNo) => !saved.has(sceneNo));
    if (!firstMissing) break;
    const groupNumber = Math.floor((firstMissing - 1) / sceneGroupSize) + 1;
    const groupStart = (groupNumber - 1) * sceneGroupSize + 1;
    const groupEnd = Math.min(target, groupStart + sceneGroupSize - 1);
    const groupScenes = Array.from({ length: groupEnd - groupStart + 1 }, (_, index) => groupStart + index)
      .filter((sceneNo) => !saved.has(sceneNo));
    await updateProductionProgress(env, update,
      "🎬 Scene Group " + groupNumber + " • scenes " + groupStart + "-" + groupEnd +
      " • " + groupScenes.length + " remaining • " + sceneWorkerCount + " parallel workers.");

    const outcomes = await mapWithConcurrency(groupScenes, sceneWorkerCount, async (sceneNo) => {
      const claimToken = update?.production_lock_owner
        ? String(update.production_lock_owner).replace(/[^A-Za-z0-9_-]/g, "").slice(0, 80) + ":scene:" + sceneNo + recoverySuffix
        : crypto.randomUUID();
      let previousSceneError = null;
      try {
        for (let attempt = 1; attempt <= 32; attempt += 1) {
          const attemptResult = await step.do(
            "scene-prompt-" + sceneNo + "-attempt-" + attempt + recoverySuffix,
            { retries: { limit: 1, delay: "20 seconds", backoff: "exponential" }, timeout: "10 minutes" },
            async () => {
              const acquired = await claimScenePrompt(env.DB, project.project_id, sceneNo, claimToken);
              if (!acquired) return { claimed: false };
              const batchContext = await approvedProjectContext(env, update);
              if (!batchContext) throw new Error("Approved project is unavailable for scene " + sceneNo + ".");
              const alreadySaved = (batchContext.project.production?.scenes || [])
                .some((scene) => Number(scene.scene) === sceneNo && scene.image_prompt);
              if (alreadySaved) return { saved: true, alreadySaved: true, scene: null, claimToken };
              try {
                const updated = await generateProductionPack(
                  env,
                  batchContext.project,
                  async () => {},
                  {
                    stage: "scenes",
                    sceneRange: { start: sceneNo, end: sceneNo },
                    sceneAttempt: attempt,
                    previousSceneError,
                    persistSceneCheckpoint: false
                  }
                );
                const scene = (updated.production?.scenes || []).find((item) => Number(item.scene) === sceneNo && item.image_prompt);
                if (!scene) throw new Error("Scene Agent returned without a durable scene prompt for scene " + sceneNo + ".");
                return { saved: true, scene, claimToken, attempt };
              } catch (error) {
                if (error?.code === "SCENE_VALIDATION" || /^SCENE_VALIDATION:/.test(String(error?.message || error))) {
                  return { saved: false, validation_error: String(error?.message || error).slice(0, 700) };
                }
                throw error;
              }
            }
          );
          if (update?.production_lock_owner) {
            const lockAlive = await heartbeatProductionWorkflowLock(
              env.DB, project.project_id, update.production_lock_owner, "parallel scene " + sceneNo
            );
            if (!lockAlive) throw new Error("Production workflow lock was lost during parallel scene generation.");
          }
          if (attemptResult?.saved) {
            if (attemptResult.scene?.image_prompt) {
              await saveDepartmentCheckpoint(env.DB, {
                projectId: project.project_id, scriptVersion, department: "scene",
                taskKey: "scene-" + String(sceneNo).padStart(4, "0"),
                status: "ready", attempt: attemptResult.attempt || attempt,
                payload: { scene: attemptResult.scene }
              });
            }
            return { sceneNo, scene: attemptResult.scene, claimToken: attemptResult.claimToken || claimToken };
          }
          if (attemptResult?.claimed === false) {
            const latest = await approvedProjectContext(env, update);
            const existing = (latest?.project.production?.scenes || [])
              .find((scene) => Number(scene.scene) === sceneNo && scene.image_prompt);
            if (existing) return { sceneNo, scene: existing, claimToken, alreadySaved: true };
            if (attempt < 32) {
              if (attempt === 1) {
                await updateProductionProgress(env, update,
                  "🟡 Scene " + sceneNo + " is already being generated by another active worker. Waiting for its saved checkpoint; duplicate generation remains blocked.");
              }
              // Scene prompt claims have a 15-minute lease. Wait for the owner
              // to checkpoint/release, then retry the atomic claim. This avoids
              // failing the entire story on a harmless duplicate workflow.
              await step.sleep(
                "wait-scene-prompt-claim-" + sceneNo + "-" + attempt + recoverySuffix,
                "30 seconds"
              );
              continue;
            }
            throw new Error("Scene " + sceneNo + " remained claimed after the 15-minute worker lease window; saved project assets are preserved for safe retry.");
          }
          previousSceneError = attemptResult?.validation_error || "Scene prompt validation failed.";
        }
        throw new Error("Scene " + sceneNo + " failed validation after 3 durable attempts. Saved scenes are preserved. Last validation: " + String(previousSceneError || "unknown validation error"));
      } catch (error) {
        await releaseScenePromptClaim(env.DB, project.project_id, sceneNo, claimToken);
        return { sceneNo, claimToken, error };
      }
    });

    const successful = outcomes.filter((outcome) => !outcome.error);
    if (successful.length) {
      context = await approvedProjectContext(env, update);
      if (!context) throw new Error("Approved project disappeared before the parallel scene checkpoint.");
      project = context.project;
      const merged = new Map((project.production?.scenes || []).map((scene) => [Number(scene.scene), scene]));
      for (const outcome of successful) {
        if (outcome.scene?.image_prompt) merged.set(outcome.sceneNo, outcome.scene);
      }
      project.production = {
        ...(project.production || {}),
        scenes: [...merged.values()].sort((a, b) => Number(a.scene) - Number(b.scene)),
        scene_count: merged.size,
        target_scene_count: target,
        status: "generating",
        scene_status: "generating"
      };
      project.status = "scene_generating";
      await saveProject(env, project);
      for (const outcome of successful) {
        await completeScenePromptClaim(env.DB, project.project_id, outcome.sceneNo, outcome.claimToken);
      }
      await updateProductionProgress(env, update,
        "✅ Scene checkpoint saved • " + project.production.scene_count + "/" + target +
        " prompts • batch checkpoint saved.");

      // Yield after each four-scene group. A fresh Workflow instance gets its
      // own Cloudflare subrequest budget, while all approved assets remain saved.
      const nextMissingScene = Array.from({ length: target }, (_, index) => index + 1)
        .find((sceneNo) => !merged.has(sceneNo));
      if (nextMissingScene) {
        const statusRef = await env.DB.prepare(
          "SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1"
        ).bind(project.project_id).first();
        if (!statusRef?.ref) {
          throw new Error("Scene checkpoint saved, but the approval reference is missing; automatic continuation could not be queued.");
        }
        if (!env.TELEGRAM_WORKFLOW?.create) {
          throw new Error("Scene checkpoint saved, but the Durable Workflow binding is unavailable; automatic continuation could not be queued.");
        }
        const continuation = {
          callback_query: {
            from: { id: Number(update?.callback_query?.from?.id || context.chatId) },
            message: { chat: { id: context.chatId } },
            data: "approve:" + statusRef.ref
          },
          auto_approved_project: true,
          auto_scene_resume: true
        };
        const workflowId = "scene-" + crypto.randomUUID(); // Keep the instance ID within Cloudflare Workflows limits; project/scene identity is already in params and checkpoints.
        await env.TELEGRAM_WORKFLOW.create({ id: workflowId, params: { update: continuation } });
        await updateProductionProgress(env, update,
          "🟡 Scene batch saved (" + merged.size + "/" + target + "). Next batch begins at scene " +
          nextMissingScene + " in a fresh Workflow instance.");
        return {
          status: "waiting",
          paused: true,
          scenes_saved: merged.size,
          target_scene_count: target,
          next_scene: nextMissingScene
        };
      }
    }

    const failed = outcomes.find((outcome) => outcome.error);
    if (failed) {
      throw failed.error;
    }
  }

  context = await approvedProjectContext(env, update);
  if (!context) throw new Error("Approved project is unavailable after Scene Agent completion.");
  project = context.project;
  const scenes = project.production?.scenes || [];
  const complete = Array.from({ length: target }, (_, index) => index + 1)
    .every((sceneNo) => scenes.some((scene) => Number(scene.scene) === sceneNo && scene.image_prompt));
  if (!complete) throw new Error("Scene Agent checkpoint loop stopped early: " + scenes.length + "/" + target + " prompts saved.");
  project.production = { ...(project.production || {}), scene_count: scenes.length, target_scene_count: target, scene_status: "ready", status: "ready" };
  project.status = "production_pack_ready";
  await saveProject(env, project);
  await updateProductionProgress(env, update, "✅ Scene Agent saved prompts: " + scenes.length + "/" + target + ". Every numbered scene was verified and checkpointed.");
  return { scenes: scenes.length, status: project.status, workers: sceneWorkerCount };
}

export async function generateApprovedProductionStage(env, update) {
  const character = await generateApprovedCharacterStage(env, update);
  const scene = await generateApprovedSceneStage(env, update);
  return { character, scene, scenes: scene.scenes || 0, status: scene.status || character.status };
}

export async function prepareApprovedDialogueStage(env, update) {
  const context = await approvedProjectContext(env, update);
  if (!context) return { skipped: true, reason: "approved project not found" };
  const { project } = context;
  const hasSceneDialogue = (project.production?.scenes || []).some((scene) =>
    Array.isArray(scene.dialogues) && scene.dialogues.some((line) => String(line?.text || "").trim())
  );
  if (!hasSceneDialogue) {
    project.voice = { ...(project.voice || {}), character_dialogue: null };
    project.status = "voice_ready";
    await saveProject(env, project);
    return { skipped: true, reason: "no scene-specific dialogue is required" };
  }
  const narratorReady = project.voice?.status === "ready" &&
    Number(project.voice?.duration_seconds) > 0 && Boolean(project.voice?.file_id);
  if (!narratorReady) {
    throw new Error("Mithi Dialogue Agent requires the saved narration audio checkpoint first.");
  }
  const dialogueCheckpoint = buildPendingMithiDialogueCheckpoint(
    project, project.voice_profile?.narrator_voice || env.GEMINI_TTS_VOICE || "Kore"
  );
  if (!dialogueCheckpoint) {
    project.voice = { ...(project.voice || {}), character_dialogue: null };
    project.status = "voice_ready";
    await saveProject(env, project);
    return { skipped: true, reason: "no spoken character dialogue remains after text cleanup" };
  }
  project.voice = {
    ...(project.voice || {}),
    character_dialogue: { ...(project.voice?.character_dialogue || {}), ...dialogueCheckpoint }
  };
  project.status = "voice_ready";
  await saveProject(env, project);
  await updateProductionProgress(env, update,
    "✅ Dialogue script and locked character voices verified. Gemini TTS bypassed; free Mithi v1 Edge CPU synthesis is deferred to the cloud render runner. Dialogue audio will be checkpointed to private Drive before video encoding.");
  return {
    status: project.status, character_dialogue: "pending_cpu_tts",
    turns: dialogueCheckpoint.turns, provider: "Mithi v1 Edge"
  };
}

export async function generateApprovedVoiceStage(env, update, options = {}) {
  const narrationOnly = options.narrationOnly === true;
  const dialogueOnly = options.dialogueOnly === true;
  if (narrationOnly && dialogueOnly) throw new Error("Voice Agent cannot run narration-only and dialogue-only modes together.");
  const context = await approvedProjectContext(env, update);
  if (!context) return { skipped: true, reason: "approved project not found" };
  const { project, chatId } = context;
  const scriptVersion = await createScriptVersion(project.files?.["scripts/narration.txt"]);
  const savedVoice = await getDepartmentCheckpoint(env.DB, {
    projectId: project.project_id, scriptVersion, department: "voice", taskKey: "narration-audio"
  });
  if (project.voice?.status !== "ready" && savedVoice?.status === "ready" &&
      savedVoice.payload?.voice?.status === "ready") {
    project.voice = savedVoice.payload.voice;
    if (["script_approved", "voice_generating", "voice_failed"].includes(project.status)) project.status = "voice_ready";
    await saveProject(env, project);
  }

  const hasSceneDialogue = (project.production?.scenes || []).some((scene) =>
    Array.isArray(scene.dialogues) && scene.dialogues.some((line) => String(line?.text || "").trim())
  );
  const narratorReady = project.voice?.status === "ready" && Number(project.voice?.duration_seconds) > 0 &&
    Boolean(project.voice?.file_id);
  // Older projects may have a narrator file generated before storyboard dialogue
  // existed. Never reuse that track once scene dialogue is present.
  const narratorTrackIsDialogueSafe = project.voice?.narration_mode === "narration_only_v1";
  const narratorNeedsRefresh = hasSceneDialogue && !narratorTrackIsDialogueSafe;
  const dialogueStatus = String(project.voice?.character_dialogue?.status || "");
  const dialogueReady = (dialogueStatus === "preview_ready" && Boolean(project.voice?.character_dialogue?.file_id)) ||
    (dialogueStatus === "pending_cpu_tts" && project.voice?.character_dialogue?.provider === "Mithi v1 Edge");

  // A previously generated narrator track may predate scene extraction. Reuse it,
  // but do not skip the Voice Agent until newly extracted character dialogue exists.
  if (narratorReady && !narratorNeedsRefresh && (narrationOnly || !hasSceneDialogue || dialogueReady)) {
    if (!savedVoice || savedVoice.status !== "ready") {
      await saveDepartmentCheckpoint(env.DB, {
        projectId: project.project_id, scriptVersion, department: "voice", taskKey: "narration-audio",
        status: "ready", payload: { voice: project.voice }
      });
    }
    return { skipped: true, status: project.status, reason: narrationOnly ? "saved narrator track reused" : "saved narration and scene dialogue reused" };
  }
  if (dialogueOnly && !hasSceneDialogue) {
    return { skipped: true, status: project.status, reason: "no scene-specific dialogue is required" };
  }
  if (dialogueOnly && !narratorReady) {
    throw new Error("Dialogue Audio Agent requires the Narration Agent checkpoint first.");
  }

  if (!["script_approved", "production_pack_generating", "production_pack_failed", "production_pack_ready", "character_ready", "scene_generating", "voice_generating", "voice_failed", "voice_ready"].includes(project.status)) {
    throw new Error("Voice stage requires an approved narration script. Current status: " + project.status);
  }
  project.status = "voice_generating";
  await saveProject(env, project);
  await updateProductionProgress(env, update, "🎙️ Audio preparation started…");
  const voiceEnv = project.voice_profile?.narrator_voice
    ? { ...env, GEMINI_TTS_VOICE: project.voice_profile.narrator_voice }
    : env;

  let narrator = project.voice;
  if ((!narratorReady || narratorNeedsRefresh) && !dialogueOnly) {
    const result = await generateNarrationAudio(voiceEnv, project, (message) =>
      updateProductionProgress(env, update, "🎙️ " + message)
    );
    const sentAudio = await sendAudioFile(env, chatId, result.audio, result.filename, "UNTRACED narrator | " + project.topic);
    narrator = {
      status: "ready", narration_mode: "narration_only_v1", filename: result.filename,
      file_id: sentAudio?.audio?.file_id || sentAudio?.document?.file_id || null,
      file_unique_id: sentAudio?.audio?.file_unique_id || null,
      bytes: result.bytes, parts: result.parts, duration_seconds: result.duration_seconds,
      provider: "Gemini TTS", voice: project.voice_profile?.narrator_voice || env.GEMINI_TTS_VOICE || "Kore"
    };
  }

  let dialogueAudio = narrationOnly ? (project.voice?.character_dialogue || null) : null;
  if (hasSceneDialogue && !narrationOnly) {
    const dialogueCheckpoint = buildPendingMithiDialogueCheckpoint(
      { ...project, voice: narrator || project.voice },
      project.voice_profile?.narrator_voice || env.GEMINI_TTS_VOICE || "Kore"
    );
    dialogueAudio = dialogueCheckpoint
      ? { ...(project.voice?.character_dialogue || {}), ...dialogueCheckpoint }
      : null;
  }

  project.voice = { ...narrator, status: "ready", character_dialogue: dialogueAudio };
  project.status = "voice_ready";
  if (project.series?.enabled) {
    const partIndex = Number(project.series.current_part || 1) - 1;
    if (project.series.parts?.[partIndex]) {
      project.series.parts[partIndex] = { ...project.series.parts[partIndex], audio_status: "ready" };
    }
  }
  await saveProject(env, project);
  await saveDepartmentCheckpoint(env.DB, {
    projectId: project.project_id, scriptVersion, department: "voice", taskKey: "narration-audio",
    status: "ready", payload: { voice: project.voice }
  });
  await updateProductionProgress(env, update, dialogueAudio?.status === "pending_cpu_tts"
    ? "✅ Narration ready. Character dialogue queued for free Mithi v1 Edge CPU synthesis during cloud rendering; Gemini dialogue TTS is bypassed. Dialogue audio will be saved to private Drive before encoding.\n🧩 Preparing scene timing and Google Flow handoff…"
    : dialogueAudio
      ? "✅ Narration ready; saved character dialogue checkpoint reused.\n🧩 Preparing scene timing and Google Flow handoff…"
      : "✅ Narration audio ready. No character dialogue was authored for these scenes.\n🧩 Preparing scene timing and Google Flow handoff…");
  return { status: project.status, voice: project.voice.status, character_dialogue: dialogueAudio?.status || "not_required", provider: dialogueAudio?.provider || null, narrator_reused: narratorReady };
}

export async function deliverApprovedFlowManifest(env, update) {
  const context = await approvedProjectContext(env, update);
  if (!context) return { skipped: true, reason: "approved project not found" };
  const { project } = context;
  const scriptVersion = await createScriptVersion(project.files?.["scripts/narration.txt"]);
  const savedFlow = await getDepartmentCheckpoint(env.DB, {
    projectId: project.project_id, scriptVersion, department: "flow", taskKey: "scene-manifest"
  });
  if (savedFlow?.status === "ready" && savedFlow.payload?.flow?.status === "manifest_prepared" &&
      project.flow?.status !== "manifest_prepared") {
    project.flow = savedFlow.payload.flow;
    if (project.status === "voice_ready" || project.status === "production_pack_ready") project.status = "flow_assets_pending";
    await saveProject(env, project);
  }
  if (!hasCompleteScenePrompts(project) || project.production?.scene_status !== "ready") {
    throw new Error("Flow Agent is blocked until every numbered scene prompt is saved and Scene Agent marks 100% complete.");
  }
  // Another ready agent (for example Character References) may save a stale
  // project snapshot while narration is generating and leave the top-level
  // status behind. The narration artifact/checkpoint is authoritative here.
  if (!hasCompletedNarration(project)) {
    throw new Error("Flow Agent is waiting for the saved narration audio checkpoint. Voice status: " +
      String(project.voice?.status || "missing") + "; project status: " + String(project.status || "unknown") + ".");
  }
  if (project.status !== "flow_assets_pending") {
    project.status = "flow_assets_pending";
    await saveProject(env, project);
  }
  if (project.flow?.status === "manifest_prepared") {
    if (!project.flow.animatic || project.flow.animatic_status !== "ready") {
      const manifest = buildFlowManifest(project);
      const animatic = buildAnimaticTimeline(manifest);
      project.flow = {
        ...project.flow, animatic_status: "ready", animatic,
        updated_at: new Date().toISOString()
      };
      await saveProject(env, project);
    }
    if (!savedFlow || savedFlow.status !== "ready" || !savedFlow.payload?.animatic) {
      await saveDepartmentCheckpoint(env.DB, {
        projectId: project.project_id, scriptVersion, department: "flow", taskKey: "scene-manifest",
        status: "ready", payload: {
          flow: project.flow, scene_count: project.production?.scenes?.length || 0,
          animatic: project.flow.animatic
        }
      });
    }
    return { skipped: true, status: project.flow.status, animatic_status: project.flow.animatic_status };
  }
  await updateProductionProgress(env, update, "🧩 Preparing scene timing for automatic image generation…");
  const manifest = buildFlowManifest(project);
  const animatic = buildAnimaticTimeline(manifest);
  project.flow = {
    status: "manifest_prepared",
    scene_count: manifest.scenes.length,
    animatic_status: "ready",
    animatic,
    updated_at: new Date().toISOString()
  };
  project.status = "flow_assets_pending"; await saveProject(env, project);
  await saveDepartmentCheckpoint(env.DB, {
    projectId: project.project_id, scriptVersion, department: "flow", taskKey: "scene-manifest",
    status: "ready", payload: { flow: project.flow, scene_count: manifest.scenes.length, animatic }
  });
  await updateProductionProgress(env, update,
    "✅ Animatic timeline prepared: " + animatic.scene_count + " scenes, " + animatic.runtime_seconds + "s, 24fps timing plan. This is the editable timing/storyboard plan; rendered preview comes after keyframes.");
  return { status: project.status, scenes: manifest.scenes.length, animatic_status: animatic.status };
}

async function deferImageQcProviderFailure(env, update, project, scene, error, generated, total, sourceBytes = null, checkpoint = null, reportProgress = null, onDeferred = null, candidateIsNew = false) {
  const quotaExhausted = String(error?.code || "") === "workers_ai_daily_neuron_limit";
  if (!quotaExhausted && !error?.retryable) return null;
  const now = new Date().toISOString();
  // Persist a newly generated candidate before pausing so a quota reset or
  // transient vision outage resumes QC from Drive instead of regenerating it.
  if ((candidateIsNew || !scene.drive_file_id) && sourceBytes instanceof Uint8Array && sourceBytes.byteLength) {
    if (candidateIsNew && scene.drive_file_id && !scene.source_image_checkpoint) {
      scene.source_image_checkpoint = {
        type: "private_google_drive",
        drive_file_id: scene.drive_file_id,
        preserved_at: now
      };
    }
    const stored = await uploadPrivateDriveImage(
      env, String(project.owner_user_id), project.project_id, scene.scene, sourceBytes
    );
    scene.drive_file_id = stored.drive_file_id;
    scene.drive_file_name = stored.drive_file_name;
    scene.image_status = "generated_pending_qc";
  }
  scene.qc = {
    status: "retry_pending",
    attempt: Number(scene.qc?.attempt || 0),
    issues: [quotaExhausted
      ? "Free Workers AI Neuron allocation exhausted during visual QC; source preserved for retry after reset."
      : "Temporary visual QC provider failure; source preserved for a bounded retry."],
    last_error: String(error?.message || error).slice(0, 300),
    retry_after_supervisor: true,
    checked_at: now
  };
  project.status = "images_generating";
  project.images = {
    ...(project.images || {}),
    status: quotaExhausted ? "paused_daily_neuron_limit" : "generating",
    generated,
    total
  };
  if (quotaExhausted) {
    project.images.neuron_quota = {
      status: "exhausted",
      provider: "Cloudflare Workers AI Moondream 3.1 visual QC",
      limit_neurons_per_day: Number(error?.quota?.limit_neurons_per_day) || 10000,
      reset_policy: String(error?.quota?.reset_policy || "Cloudflare provider daily reset (00:00 UTC)"),
      detected_at: now
    };
  }
  const deferred = {
    status: quotaExhausted ? "paused_daily_neuron_limit" : "pending_qc_retry",
    scene: Number(scene.scene),
    generated,
    total,
    source_preserved: true,
    paused: quotaExhausted
  };
  if (typeof onDeferred === "function") onDeferred(deferred);
  if (typeof checkpoint === "function") await checkpoint(scene);
  else await saveProject(env, project);
  const message = quotaExhausted
    ? "⏸️ Cloudflare free Neuron quota was exhausted during scene visual QC. The original scene source is preserved; no paid fallback or unverified QC approval. Retry after the daily reset."
    : "🟠 Scene visual QC provider is temporarily unavailable. The source is preserved and the scene remains unapproved until the supervisor can retry.";
  if (typeof reportProgress === "function") await reportProgress(message);
  else await updateProductionProgress(env, update, message);
  return deferred;
}

export async function generateApprovedImagesStage(env, update, parentWorkflowId = null, options = {}) {
  const context = await approvedProjectContext(env, update);
  if (!context) return { skipped: true, reason: "approved project not found" };
  let project = context.project;
  const { chatId } = context;
  const scriptVersion = await createScriptVersion(project.files?.["scripts/narration.txt"]);
  const savedImageScenes = await listDepartmentCheckpoints(env.DB, {
    projectId: project.project_id, scriptVersion, department: "image"
  });
  if (savedImageScenes.length) {
    const recovered = new Map((project.production?.scenes || []).map((scene) => [Number(scene.scene), scene]));
    let changed = false;
    for (const item of savedImageScenes) {
      const scene = item.payload?.scene;
      const sceneNo = Number(scene?.scene);
      if (item.status === "ready" && Number.isInteger(sceneNo) && sceneNo > 0 && imageCheckpointReady(scene)) {
        const existing = recovered.get(sceneNo);
        if (!imageCheckpointReady(existing)) changed = true;
        recovered.set(sceneNo, scene);
      }
    }
    if (changed) {
      project.production.scenes = [...recovered.values()].sort((a, b) => Number(a.scene) - Number(b.scene));
      await saveProject(env, project);
    }
  }
  const partialSceneMode = options.partialSceneMode === true;
  const requestedSceneNumbers = partialSceneMode
    ? [...new Set((Array.isArray(options.sceneNumbers) ? options.sceneNumbers : []).map(Number).filter((value) => Number.isInteger(value) && value > 0))]
    : [];
  if (partialSceneMode && !requestedSceneNumbers.length) {
    throw new Error("Per-scene Image handoff requires at least one valid scene number.");
  }
  if (!partialSceneMode && (!hasCompleteScenePrompts(project) || project.production?.scene_status !== "ready" || project.flow?.status !== "manifest_prepared")) {
    throw new Error("Image Agent is blocked until all scene prompts are complete and the Flow manifest is prepared.");
  }
  let scenes = [...(project.production?.scenes || [])].sort((a, b) => Number(a.scene) - Number(b.scene));
  if (!scenes.length) throw new Error("No approved scene prompts are available for image generation.");
  const totalSceneCount = Math.max(scenes.length, Number(project.production?.target_scene_count || scenes.length));
  const selectedScenes = partialSceneMode
    ? scenes.filter((scene) => requestedSceneNumbers.includes(Number(scene.scene)) && scene.image_prompt)
    : scenes;
  if (partialSceneMode && selectedScenes.length !== requestedSceneNumbers.length) {
    throw new Error("Per-scene Image handoff is waiting for a saved prompt for every requested scene.");
  }
  const flowImportOnly = project.production?.image_generation_mode === "flow_import_only" && env.UNTRACED_FORCE_FLOW_IMPORT_ONLY === "true";
  if (project.production?.image_generation_mode === "flow_import_only" && !flowImportOnly) {
    project.production.image_generation_mode = "background_only";
    project.production.image_generation_mode_migrated_at = new Date().toISOString();
  }
  const backgroundOnly = !flowImportOnly && project.production?.image_generation_mode !== "full_scene";
  if (backgroundOnly) project.production.image_generation_mode = "background_only";
  if (flowImportOnly) {
    const flowScenes = partialSceneMode ? selectedScenes : scenes;
    const missingFlowSources = flowScenes.filter((scene) => !scene.drive_file_id && !scene.image_file_id);
    if (missingFlowSources.length) {
      if (!partialSceneMode) project.status = "images_generating";
      if (!partialSceneMode) {
        project.images = { ...(project.images || {}), status: "awaiting_flow_images", provider: "Google Flow", generated: scenes.filter((scene) => imageCheckpointReady(scene)).length, total: totalSceneCount };
        await saveProject(env, project);
      }
      await updateProductionProgress(env, update,
        "🟡 Google Flow import only: " + (flowScenes.length - missingFlowSources.length) + "/" + flowScenes.length + " selected scene sources received. Waiting for Flow images for scenes " + missingFlowSources.slice(0, 12).map((scene) => scene.scene).join(", ") + ". No FLUX/Cloudflare image generation was called.");
      return { status: "awaiting_flow_images", missing_scenes: missingFlowSources.map((scene) => Number(scene.scene)), total: flowScenes.length };
    }
  } else if (!env.IMAGE_WORKER?.fetch) {
    throw new Error("Dedicated Image Worker service binding is missing. Deploy untraced-image-engine before the Telegram Worker.");
  }
  if (selectedScenes.every((scene) => imageCheckpointReady(scene))) {
    if (partialSceneMode) return { skipped: true, images: selectedScenes.length, status: "ready", scene_numbers: requestedSceneNumbers };
    project.status = "images_ready";
    const visualQcPending = scenes.some((scene) => scene.qc?.status === "deferred");
    project.images = {
      ...(project.images || {}), status: "ready", generated: totalSceneCount, total: totalSceneCount,
      qc: { ...(project.images?.qc || {}), status: visualQcPending ? "deferred" : "passed",
        ...(visualQcPending ? { deferred_reason: "preview_first_production", completed: totalSceneCount } : { approved: totalSceneCount }),
        total: totalSceneCount }
    };
    await saveProject(env, project);
    return { skipped: true, images: totalSceneCount, status: "ready", project_status: project.status };
  }
  if (!backgroundOnly && (project.production?.character_bible?.characters || []).length
      && project.production?.character_references?.status !== "ready") {
    throw new Error("Full-scene Image Agent is blocked until every canonical character reference is checkpointed in private Drive.");
  }

  // Each durable image handoff processes exactly one scene. The Scene Agent
  // bounds concurrent handoffs to two separate Workflow steps, preventing a
  // single invocation from exhausting Cloudflare's subrequest budget.
  const imageConcurrency = 1;
  const batch = selectNextImageBatch(selectedScenes, imageConcurrency);
  if (!batch.length) return { skipped: true, status: "ready", scene_numbers: requestedSceneNumbers };
  if (!partialSceneMode) project.status = "images_generating";
  const priorNeuronQuota = project.images?.neuron_quota;
  project.images = { ...(project.images || {}), provider: flowImportOnly ? "Google Flow (manual source import; no AI image API)" : (backgroundOnly ? "Cloudflare Workers AI FLUX.2 Klein 4B (background-only, portrait 576x1024)" : "Cloudflare Workers AI FLUX.2 Klein 4B (reference-guided) / FLUX.1 schnell (text-only)"), ...(flowImportOnly ? {} : { daily_free_limit: 100 }), status: "generating", batch_concurrency: imageConcurrency };
  if (priorNeuronQuota?.status === "exhausted") {
    project.images.neuron_quota = { ...priorNeuronQuota, status: "retrying_after_reset", last_retry_at: new Date().toISOString() };
  }
  await saveProject(env, project);
  await updateProductionProgress(env, update, flowImportOnly
    ? "📥 Google Flow source import started (maximum 2 scenes in parallel). Existing Flow images will be structurally validated and checkpointed to private Drive; visual QC is deferred. No image-generation API or paid fallback."
    : (backgroundOnly
      ? "🎨 Background-only generation started. Ready character PNGs and rigs are not sent to Image Agent; only environment plates are generated. No paid fallback."
      : "🎨 Free 2D anime scene generation started (maximum 2 scenes in parallel). Canonical character references use FLUX.2 Klein; text-only scenes use FLUX.1 schnell. No paid fallback."));
  const usageDate = new Date().toISOString().slice(0, 10);
  let generated = scenes.filter((scene) => imageCheckpointReady(scene)).length;

  // Scenes in the same bounded batch often share canonical character references.
  // Reuse the in-flight download only within this invocation/project; never share
  // private bytes across users or workflow runs. Failed downloads are evicted so
  // a later retry can make a fresh request.
  let driveLibraryAssets = [];
  let driveLibraryStatus = "unavailable";
  try {
    // Always search the reusable image library, including background-only runs.
    // Character PNGs/rig parts remain excluded from the background-only prompt.
    const library = await listDriveLibraryReferenceImages(env, String(project.owner_user_id));
    driveLibraryAssets = library.assets;
    driveLibraryStatus = library.truncated ? "scan_incomplete"
      : (driveLibraryAssets.length ? "connected_with_reference_assets" : "connected_no_reference_assets");
    project.images.asset_library = {
      status: driveLibraryStatus,
      reference_images_found: driveLibraryAssets.length,
      production_approved_images_found: driveLibraryAssets.filter((asset) => asset.production_approved).length,
      folders_scanned: library.folders_read, scan_truncated: library.truncated,
      folder_id: String(env.UNTRACED_MASTER_ASSET_FOLDER_ID || "1_JKA9aEvuON20yb0WVH3-OimS1nL3xP_"),
      updated_at: new Date().toISOString()
    };
  } catch (error) {
    driveLibraryStatus = "access_unavailable";
    project.images.asset_library = {
      status: driveLibraryStatus, approved_images_found: 0,
      reason: String(error?.message || error).slice(0, 240), updated_at: new Date().toISOString()
    };
    console.warn("UNTRACED master asset library lookup failed; generation will pause rather than duplicate an unsearched asset.", String(error?.message || error).slice(0, 240));
  }
  const usedLibraryAssetIds = new Set();
  await saveProject(env, project);
  const characterReferenceDownloads = new Map();
  const getCharacterReferenceBytes = async (fileId) => {
    const key = String(fileId || "");
    if (!key) throw new Error("Character reference Drive file ID is missing.");
    let pending = characterReferenceDownloads.get(key);
    if (!pending) {
      pending = downloadPrivateDriveImage(env, String(project.owner_user_id), key);
      characterReferenceDownloads.set(key, pending);
    }
    try {
      return await pending;
    } catch (error) {
      if (characterReferenceDownloads.get(key) === pending) characterReferenceDownloads.delete(key);
      throw error;
    }
  };

  const sceneCheckpoint = async (scene) => {
    const checkpoint = buildSceneCheckpointUpdate(project, scene);
    const now = new Date().toISOString();
    const result = partialSceneMode
      ? await env.DB.prepare(`UPDATE projects
          SET updated_at = ?, project_json = json_set(project_json, ?, json(?), '$.updated_at', ?)
          WHERE project_id = ?`)
          .bind(now, checkpoint.scene_path, checkpoint.scene_json, now, project.project_id).run()
      : await env.DB.prepare(`UPDATE projects
          SET status = ?, updated_at = ?,
              project_json = json_set(project_json, ?, json(?), '$.status', ?, '$.images', json(?), '$.updated_at', ?)
          WHERE project_id = ?`)
          .bind(checkpoint.status, now, checkpoint.scene_path, checkpoint.scene_json,
            checkpoint.status, checkpoint.images_json, now, project.project_id).run();
    if (result?.meta?.changes === 0) throw new Error("Scene checkpoint project row disappeared: " + project.project_id);
    await saveDepartmentCheckpoint(env.DB, {
      projectId: project.project_id, scriptVersion, department: "image",
      taskKey: "scene-" + String(scene.scene).padStart(4, "0"),
      status: imageCheckpointReady(scene) ? "ready" : "generating",
      payload: { scene }
    });
    project.updated_at = now;
  };
  let progressQueue = Promise.resolve();
  const reportImageProgress = (message) => {
    const task = progressQueue.then(() => updateProductionProgress(env, update, message, project));
    progressQueue = task.catch(() => {});
    return task;
  };
  let batchPause = null;
  const noteBatchPause = (result) => {
    if (!result) return;
    const priority = (status) => status === "paused_daily_neuron_limit" ? 3
      : status === "paused_daily_free_limit" ? 2 : 1;
    if (!batchPause || priority(result.status) > priority(batchPause.status)) batchPause = result;
  };
  let batchResults;
  try {
    batchResults = await mapWithConcurrency(batch, imageConcurrency, async (scene) => {
    const sceneStartedAt = Date.now();
    let referenceDownloadMs = 0;
    let imageGenerationMs = 0;
    let imageQcMs = 0;
    let driveUploadMs = 0;
    const bible = project.production?.character_bible || {};
    const sceneCharacterNames = Array.isArray(scene.characters) ? scene.characters.map(String) : [];
    let sceneCharacterRecords = (bible.characters || []).filter((character) =>
      sceneCharacterNames.includes(String(character.id || "")) || sceneCharacterNames.includes(String(character.name || ""))
    );
    const unmatchedSceneCharacters = sceneCharacterNames.filter((name) =>
      !(bible.characters || []).some((character) => name === String(character.id || "") || name === String(character.name || ""))
    );
    if (unmatchedSceneCharacters.length) {
      throw new Error("Scene " + scene.scene + " references characters missing from the Character Bible: " + unmatchedSceneCharacters.join(", "));
    }
    if (!sceneCharacterRecords.length && (bible.characters || []).length <= 4) {
      sceneCharacterRecords = bible.characters || [];
    }
    if (!sceneCharacterRecords.length && (bible.characters || []).length > 4) {
      throw new Error("Scene " + scene.scene + " must identify its characters before reference-guided image generation.");
    }
    const sceneImagePolicy = resolveSceneImageReferencePolicy({
      backgroundOnly,
      characterCount: sceneCharacterRecords.length
    });
    const sceneBackgroundOnly = sceneImagePolicy.backgroundOnly;
    const characters = sceneCharacterRecords.map((character) =>
      [character.name, character.age_range, character.face_and_hair, character.body_and_posture, character.fixed_costume, character.distinctive_details].filter(Boolean).join(", ")
    );
    const characterReferenceInputs = [];
    if (!sceneBackgroundOnly) for (const character of sceneCharacterRecords) {
      const characterId = String(character.character_id || character.id || "");
      const reference = project.production?.character_assets?.[characterId]?.reference_preview;
      if (!reference?.drive_file_id) {
        throw new Error("Scene " + scene.scene + " is blocked: FLUX.2 reference preview for " + (character.name || characterId) + " is missing from private Drive.");
      }
      const referenceDownloadStartedAt = Date.now();
      const referenceBytes = await getCharacterReferenceBytes(reference.drive_file_id);
      referenceDownloadMs += Date.now() - referenceDownloadStartedAt;
      const referenceDigest = await crypto.subtle.digest("SHA-256", referenceBytes);
      const referenceSha256 = [...new Uint8Array(referenceDigest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
      if (referenceSha256 !== String(reference.sha256 || "").toLowerCase()) {
        throw new Error("FLUX.2 reference preview for " + (character.name || characterId) + " failed its private Drive SHA-256 checkpoint.");
      }
      const referenceMimeType = detectImageMimeType(referenceBytes);
      if (referenceMimeType !== "image/png") {
        throw new Error("FLUX.2 reference preview for " + (character.name || characterId) + " is not a verified PNG.");
      }
      let referenceBinary = "";
      for (const byte of referenceBytes) referenceBinary += String.fromCharCode(byte);
      characterReferenceInputs.push({
        character_id: characterId,
        image_base64: btoa(referenceBinary),
        mime_type: referenceMimeType
      });
    }
    let backgroundReferenceInput = null;
    const libraryAsset = selectDriveLibraryImageForScene(driveLibraryAssets, scene, usedLibraryAssetIds);
    if (libraryAsset) {
      try {
        const bytes = await downloadPrivateDriveImage(env, String(project.owner_user_id), libraryAsset.id);
        const mimeType = detectImageMimeType(bytes);
        if (!["image/png", "image/jpeg", "image/webp"].includes(mimeType) || bytes.byteLength > 6 * 1024 * 1024) throw new Error("Matched library image is not a supported image under 6 MB.");
        let binary = ""; for (const byte of bytes) binary += String.fromCharCode(byte);
        backgroundReferenceInput = { image_base64: btoa(binary), mime_type: mimeType };
        usedLibraryAssetIds.add(libraryAsset.id);
        scene.asset_library = { status: "matched", file_id: libraryAsset.id, file_name: libraryAsset.name, license: libraryAsset.license, role: "background_reference", production_approved: Boolean(libraryAsset.production_approved), license_review: libraryAsset.license_review };
      } catch (error) {
        scene.asset_library = { status: "download_failed", file_id: libraryAsset.id, reason: String(error?.message || error).slice(0, 180) };
        console.warn("UNTRACED library reference image could not be downloaded; generating without it.", String(error?.message || error).slice(0, 180));
      }
    } else {
      scene.asset_library = { status: driveLibraryStatus === "connected_with_reference_assets" ? "no_scene_match" : driveLibraryStatus };
      if (["access_unavailable", "scan_incomplete"].includes(driveLibraryStatus)) {
        throw new Error("Reusable asset search is not complete (" + driveLibraryStatus + "); pausing before creating a duplicate background.");
      }
    }

    const basePrompt = backgroundOnly
      ? buildBackgroundOnlyImagePrompt(scene, bible)
      : [
        "Premium hand-drawn 2D anime film keyframe, not a vector illustration. Refined expressive character line art, dimensional controlled cel shading, soft painterly gradients, detailed hair strands and fabric folds, rich illustrated environment, cinematic color grading, atmospheric perspective and believable depth.",
        bible.visual_style || "consistent premium 2D anime film art direction with hand-drawn characters and painterly backgrounds",
        characters.length ? "LOCKED CHARACTER MODEL — reproduce exactly, do not redesign: " + characters.join("; ") : "",
        characterReferenceInputs.length ? "CANONICAL REFERENCE SHEETS: use every attached reference image as the authoritative design for its corresponding character. Preserve facial identity, hair silhouette, skin tone, proportions, costume, accessories and palette; do not invent alternate designs." : "",
        backgroundReferenceInput ? "MASTER ASSET LIBRARY BACKGROUND REFERENCE: the final attached image is a background/environment reference only. Adapt its environment, architecture, landscape, lighting and palette to this scene; do not copy unrelated characters, text, logos or watermarks from it. Preserve all canonical character designs from the character references." : "",
        "COMPOSITION: clear foreground, active midground and detailed background; natural perspective; readable silhouette; motivated light and cast shadows; face and hands anatomically coherent; one specific action frozen at its most expressive instant.",
        scene.location || "",
        scene.image_prompt || "",
        (scene.negative_prompt || bible.global_negative_prompt) ? "STRICT NEGATIVE GUIDANCE: " + [scene.negative_prompt, bible.global_negative_prompt].filter(Boolean).join(", ") : "",
        "One coherent cinematic frame. No flat vector shapes, no geometric cutout puppet, no sticker-like outlines, no clip-art, no collage, no duplicated people, no broken anatomy, no floating limbs, no empty flat color backdrop, no captions, no lettering, no watermark."
      ].filter(Boolean).join(" ").slice(0, 2048);

    let acceptedBytes = null;
    let acceptedReview = null;
    let prompt = basePrompt;
    let attemptsUsed = 0;

    // Prefer the durable private Drive source when present; otherwise reuse the
    // Telegram checkpoint. Existing images are always QC'd before spending image quota.
    const selectedSource = selectSceneImageSource(scene);
    const sourceType = selectedSource?.type || null;
    let acceptedFromDrive = false;
    let acceptedFromSource = false;
    if (sourceType) {
      let sourceBytes = null;
      try {
        sourceBytes = sourceType === "private_google_drive"
          ? await downloadPrivateDriveImage(env, String(project.owner_user_id), selectedSource.file_id)
          : await downloadTelegramSceneImage(env, selectedSource.file_id);
      } catch (error) {
        if (sourceType === "telegram" && isUnsupportedTelegramImageError(error)) {
          scene.qc = {
            status: "source_unusable", attempt: 0,
            issues: ["Existing Telegram source is not a supported PNG, JPEG or WebP image."],
            checked_at: new Date().toISOString(), source: "existing_telegram_file"
          };
          await sceneCheckpoint(scene);
          await reportImageProgress(
            "🟠 Existing Telegram source for scene " + scene.scene + " is not an image; preserving its file ID and regenerating this scene through Image QC.");
        } else {
          // Drive permission/network failures are not visual defects: fail closed and
          // preserve the source instead of silently replacing it.
          throw error;
        }
      }
      if (sourceBytes) {
        let sourceReview;
        try {
          sourceReview = scene.source_image_checkpoint?.provider === "google_flow"
            ? { pass: true, review_mode: "structural_only", issues: [], confidence: 1, model: "google_flow_import" }
            : await reviewGeneratedImage(env, sourceBytes, scene, characters);
        } catch (error) {
          const deferred = await deferImageQcProviderFailure(env, update, project, scene, error, generated, totalSceneCount, sourceBytes, sceneCheckpoint, reportImageProgress, noteBatchPause, false);
          if (deferred) return deferred;
          // An unreadable/non-image source is a source defect, not a vision outage.
          // Regenerate only this scene, retaining the approved script and character lock.
          if (/supports PNG, JPEG and WEBP|empty or truncated image/i.test(String(error?.message || error))) {
            sourceReview = {
              pass: false,
              issues: ["Existing " + sourceType + " source is not a valid supported image: " + String(error?.message || error).slice(0, 180)],
              correction_prompt: "Create a fresh, valid PNG, JPEG or WebP image for this exact scene. Follow the approved script and locked character design.",
              confidence: 0
            };
          } else {
            throw error;
          }
        }
        attemptsUsed = 1;
        if (sourceReview.pass) {
          acceptedBytes = sourceBytes;
          acceptedReview = sourceReview;
          acceptedFromSource = true;
          acceptedFromDrive = sourceType === "private_google_drive";
        } else {
          scene.qc = {
            status: "rejected", attempt: 1, issues: sourceReview.issues,
            confidence: sourceReview.confidence, checked_at: new Date().toISOString(),
            source: sourceType
          };
          await sceneCheckpoint(scene);
          const correction = sourceReview.correction_prompt || sourceReview.issues.join("; ");
          prompt = (basePrompt + " CORRECTION REQUIRED — fix only these QC defects while preserving the same character identity, outfit, palette and scene: " + correction).slice(0, 2048);

          // First repair a rejected source as an image-to-image anime stylization.
          // The original source remains checkpointed; a new Drive file is created
          // only after the stylized frame independently passes Image QC.
          const stylizeReservation = await env.DB.prepare(
            "INSERT INTO ai_image_daily_usage (usage_date, image_count, updated_at) VALUES (?, 1, ?) ON CONFLICT(usage_date) DO UPDATE SET image_count = image_count + 1, updated_at = excluded.updated_at WHERE image_count < 100 RETURNING image_count"
          ).bind(usageDate, new Date().toISOString()).first();
          if (!stylizeReservation) {
            project.images.status = "paused_daily_free_limit";
            project.images.generated = generated;
            project.images.total = totalSceneCount;
            project.status = "images_generating";
            await sceneCheckpoint(scene);
            await reportImageProgress(
              "⏸️ Free daily image limit reached before scene-reference repair. Original scene image preserved; no paid fallback.");
            const deferred = { status: "paused_daily_free_limit", generated, total: totalSceneCount, paused: true, source_preserved: true };
            noteBatchPause(deferred);
            return deferred;
          }
          let referenceBase64 = "";
          for (const byte of sourceBytes) referenceBase64 += String.fromCharCode(byte);
          const referenceMimeType = detectImageMimeType(sourceBytes);
          const stylizePrompt = [
            "Transform the supplied source frame into a premium hand-drawn 2D anime film keyframe.",
            "Preserve the exact original scene composition, camera angle, framing, character count, character positions, action, expressions, wardrobe, colour identity, props and background layout.",
            "Do not add, remove, duplicate or reposition characters or objects. Do not redesign locked faces, hair or costumes.",
            "Correct only the following observed visual defects while preserving all unaffected content: " + correction,
            basePrompt
          ].join(" ").slice(0, 2048);
          const stylizeResponse = await env.IMAGE_WORKER.fetch("https://image-worker/stylize-scene", {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify({
              prompt: stylizePrompt,
              reference_image_base64: btoa(referenceBase64),
              reference_mime_type: referenceMimeType
            })
          });
          let stylizeResult;
          try { stylizeResult = await stylizeResponse.json(); }
          catch { throw new Error("Image Worker returned an unreadable scene-stylization response."); }
          if (!stylizeResponse.ok || !stylizeResult?.image || typeof stylizeResult.image !== "string") {
            if (stylizeResponse.status === 400) {
              // Invalid source dimensions/format are not transient. Preserve the
              // source and continue with bounded prompt-based image repair below.
              scene.qc = {
                status: "stylization_input_rejected", attempt: 1,
                issues: ["Reference endpoint rejected this source; original preserved for prompt-based repair."],
                last_error: String(stylizeResult?.error || "invalid_reference_input").slice(0, 240),
                checked_at: new Date().toISOString(), source: sourceType
              };
              await sceneCheckpoint(scene);
              await reportImageProgress(
                "🟠 Scene " + scene.scene + " reference format was not accepted; original preserved. Switching to bounded prompt-based image repair.");
            } else if (stylizeResponse.status === 429 && stylizeResult?.error === "workers_ai_daily_neuron_limit") {
              project.images.status = "paused_daily_neuron_limit";
              project.images.generated = generated;
              project.images.total = totalSceneCount;
              project.images.neuron_quota = {
                status: "exhausted", provider: "Cloudflare Workers AI",
                limit_neurons_per_day: Number(stylizeResult?.quota?.limit_neurons_per_day) || 10000,
                reset_policy: String(stylizeResult?.quota?.reset_policy || "Cloudflare daily free allocation reset"),
                detected_at: new Date().toISOString()
              };
              project.status = "images_generating";
              await sceneCheckpoint(scene);
              await reportImageProgress(
                "⏸️ CLOUDFLARE FREE NEURON LIMIT REACHED during scene-reference repair. Original image preserved; no paid fallback. Supervisor will retry after reset.");
              const deferred = { status: "paused_daily_neuron_limit", generated, total: totalSceneCount, paused: true, reason: "workers_ai_daily_neuron_limit", source_preserved: true };
              noteBatchPause(deferred);
              return deferred;
            } else {
              scene.qc = {
                status: "retry_pending", attempt: 1,
                issues: ["Temporary scene-reference stylization provider failure; original image preserved."],
                last_error: String(stylizeResult?.error || stylizeResponse.status).slice(0, 300),
                retry_after_supervisor: true, checked_at: new Date().toISOString(), source: sourceType
              };
              project.status = "images_generating";
              await sceneCheckpoint(scene);
              await reportImageProgress(
                "🟠 Scene-reference stylization is temporarily unavailable for scene " + scene.scene + ". Original image preserved; supervisor will retry without paid fallback.");
              const deferred = { status: "pending_stylization_retry", scene: scene.scene, source_preserved: true };
              noteBatchPause(deferred);
              return deferred;
            }
          }
          if (stylizeResponse.ok && stylizeResult?.image && typeof stylizeResult.image === "string") {
          const stylizedBinary = atob(stylizeResult.image);
          const stylizedBytes = Uint8Array.from(stylizedBinary, (char) => char.charCodeAt(0));
          let stylizedReview;
          try {
            stylizedReview = await reviewGeneratedImage(env, stylizedBytes, scene, characters);
          } catch (error) {
            const deferred = await deferImageQcProviderFailure(env, update, project, scene, error, generated, totalSceneCount, stylizedBytes, sceneCheckpoint, reportImageProgress, noteBatchPause, true);
            if (deferred) return deferred;
            throw error;
          }
          attemptsUsed = 2;
          if (stylizedReview.pass) {
            acceptedBytes = stylizedBytes;
            acceptedReview = stylizedReview;
            acceptedFromSource = true;
            acceptedFromDrive = false;
            scene.source_image_checkpoint = {
              type: sourceType,
              drive_file_id: sourceType === "private_google_drive" ? selectedSource.file_id : null,
              telegram_file_id: sourceType === "telegram" ? selectedSource.file_id : null,
              preserved_at: new Date().toISOString()
            };
          } else {
            scene.qc = {
              status: "rejected", attempt: 2, issues: stylizedReview.issues,
              confidence: stylizedReview.confidence, checked_at: new Date().toISOString(),
              source: "flux_2_klein_scene_stylization"
            };
            const stylizeCorrection = stylizedReview.correction_prompt || stylizedReview.issues.join("; ");
            prompt = (basePrompt + " CORRECTION REQUIRED — fix only these QC defects while preserving the locked character identity and approved scene: " + stylizeCorrection).slice(0, 2048);
            await sceneCheckpoint(scene);
          }
          await reportImageProgress(
            acceptedBytes
              ? "🎨 Scene " + scene.scene + " was anime-stylized from its original reference and passed Image QC; original source checkpoint preserved."
              : "🛠️ Scene-reference stylization for scene " + scene.scene + " failed independent QC; attempting bounded fresh generation.");
          }
        }
      }
    }

    if (sceneImagePolicy.reason === "large_cast_background_plate" && !acceptedBytes) {
      // More than four locked identities exceed the reference-image endpoint limit.
      // Generate a clean environment plate instead; all approved characters remain
      // locked in the private 2D rigs and are composited by the owned renderer.
      scene.image_role = "background_only";
      prompt = buildBackgroundOnlyImagePrompt(scene, bible);
    }

    for (let attempt = attemptsUsed + 1; !acceptedBytes && attempt <= 3; attempt += 1) {
      attemptsUsed = attempt;
      const reservation = await env.DB.prepare(
        "INSERT INTO ai_image_daily_usage (usage_date, image_count, updated_at) VALUES (?, 1, ?) ON CONFLICT(usage_date) DO UPDATE SET image_count = image_count + 1, updated_at = excluded.updated_at WHERE image_count < 100 RETURNING image_count"
      ).bind(usageDate, new Date().toISOString()).first();
      if (!reservation) {
        project.images.status = "paused_daily_free_limit";
        project.images.generated = generated;
        project.images.total = totalSceneCount;
        project.status = "images_generating";
        await sceneCheckpoint(scene);
        await reportImageProgress( `⏸️ Free daily image limit reached: ${generated}/${totalSceneCount} structurally saved image checkpoints ready. Remaining scenes will wait for the daily quota reset. No paid API was called.`);
        const deferred = { status: "paused_daily_free_limit", generated, total: totalSceneCount, paused: true };
        noteBatchPause(deferred);
        return deferred;
      }

      const hasCharacterReferences = !sceneBackgroundOnly && characterReferenceInputs.length > 0;
      const useReferenceGeneration = !sceneBackgroundOnly && (hasCharacterReferences || backgroundReferenceInput);
      const generationStartedAt = Date.now();
      const generationEndpoint = sceneBackgroundOnly
        ? "https://image-worker/generate-background"
        : (useReferenceGeneration ? "https://image-worker/generate-references" : "https://image-worker/generate");
      let imageResponse = await env.IMAGE_WORKER.fetch(
        generationEndpoint,
        {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(sceneBackgroundOnly
            ? { prompt, ...(backgroundReferenceInput ? { background_reference: backgroundReferenceInput } : {}) }
            : (useReferenceGeneration
              ? { prompt, reference_images: characterReferenceInputs.map(({ image_base64, mime_type }) => ({ image_base64, mime_type })), ...(backgroundReferenceInput ? { background_reference: backgroundReferenceInput } : {}) }
              : { prompt }))
        }
      );
      // Master-library images can be larger than FLUX.2's strict reference-size
      // limit. A bad background reference must not block the whole scene: retry
      // once with canonical character references only (or text-only FLUX).
      if (!imageResponse.ok && backgroundReferenceInput && imageResponse.status === 400) {
        backgroundReferenceInput = null;
        scene.asset_library = { ...(scene.asset_library || {}), status: "reference_rejected_fallback", reason: "Image Worker rejected the library image dimensions or format; generation retried without that background reference." };
        imageResponse = await env.IMAGE_WORKER.fetch(
          hasCharacterReferences ? "https://image-worker/generate-references" : "https://image-worker/generate",
          {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify(hasCharacterReferences
              ? { prompt, reference_images: characterReferenceInputs.map(({ image_base64, mime_type }) => ({ image_base64, mime_type })) }
              : { prompt })
          }
        );
      }
      let result;
      try { result = await imageResponse.json(); }
      catch { throw new Error("Image Worker returned an unreadable response for scene " + scene.scene + "."); }
      imageGenerationMs += Date.now() - generationStartedAt;
      if (!imageResponse.ok || !result?.image || typeof result.image !== "string") {
        if (imageResponse.status === 429 && result?.error === "workers_ai_daily_neuron_limit") {
          const detectedAt = new Date().toISOString();
          project.images.status = "paused_daily_neuron_limit";
          project.images.generated = generated;
          project.images.total = totalSceneCount;
          project.images.neuron_quota = {
            status: "exhausted",
            provider: "Cloudflare Workers AI",
            limit_neurons_per_day: Number(result?.quota?.limit_neurons_per_day) || 10000,
            reset_policy: String(result?.quota?.reset_policy || "Cloudflare daily free allocation reset"),
            detected_at: detectedAt
          };
          project.status = "images_generating";
          await sceneCheckpoint(scene);
          await reportImageProgress(
            "⏸️ CLOUDFLARE FREE NEURON LIMIT REACHED. Image generation is STOPPED safely at " + generated + "/" + totalSceneCount + " structurally saved scenes. No paid fallback or further Workers AI generation will be attempted. The supervisor will retry after the next daily reset; if Cloudflare still reports the limit, it will pause again.");
          const deferred = { status: "paused_daily_neuron_limit", generated, total: totalSceneCount, paused: true, reason: "workers_ai_daily_neuron_limit" };
          noteBatchPause(deferred);
          return deferred;
        }
        throw new Error("Image Worker failed for scene " + scene.scene + ": " + String(result?.error || imageResponse.status));
      }
      if (project.images?.neuron_quota?.status === "retrying_after_reset") {
        project.images.neuron_quota = { ...project.images.neuron_quota, status: "not_exhausted", recovered_at: new Date().toISOString() };
      }
      const binary = atob(result.image);
      const imageBytes = Uint8Array.from(binary, (char) => char.charCodeAt(0));
      const qcStartedAt = Date.now();
      let review;
      if (sceneBackgroundOnly) scene.image_role = "background_only";
      try {
        review = await reviewGeneratedImage(env, imageBytes, scene, sceneBackgroundOnly ? [] : characters);
      } catch (error) {
        const deferred = await deferImageQcProviderFailure(env, update, project, scene, error, generated, totalSceneCount, imageBytes, sceneCheckpoint, reportImageProgress, noteBatchPause, true);
        if (deferred) return deferred;
        throw error;
      }
      imageQcMs += Date.now() - qcStartedAt;
      if (review.pass) {
        acceptedBytes = imageBytes;
        acceptedReview = review;
        break;
      }
      scene.qc = { status: "rejected", attempt, issues: review.issues, confidence: review.confidence, checked_at: new Date().toISOString() };
      await sceneCheckpoint(scene);
      if (attempt === 3) {
        scene.qc = { status: "manual_review", attempt, issues: review.issues, correction_prompt: review.correction_prompt, confidence: review.confidence, checked_at: new Date().toISOString() };
        await sceneCheckpoint(scene);
        throw new Error("Image QC escalated scene " + scene.scene + " for manual review after 3 failed attempts: " + review.issues.join("; "));
      }
      const correction = review.correction_prompt || review.issues.join("; ");
      prompt = (basePrompt + " CORRECTION REQUIRED — fix only these QC defects while preserving the same character identity, outfit, palette and scene: " + correction).slice(0, 2048);
      await reportImageProgress(
        "🛠️ Image QC rejected scene " + scene.scene + " (attempt " + attempt + "/3): " + review.issues.join("; ") + ". Regenerating with targeted corrections.");
    }
    if (!acceptedBytes || !acceptedReview) throw new Error("Image QC did not approve scene " + scene.scene + ".");

    const driveUploadStartedAt = Date.now();
    const stored = acceptedFromDrive
      ? { drive_file_id: scene.drive_file_id, drive_file_name: scene.drive_file_name }
      : await uploadPrivateDriveImage(env, String(project.owner_user_id), project.project_id, scene.scene, acceptedBytes);
    driveUploadMs += Date.now() - driveUploadStartedAt;
    scene.performance = {
      ...(scene.performance || {}),
      image_generation_ms: imageGenerationMs,
      character_reference_download_ms: referenceDownloadMs,
      image_qc_ms: imageQcMs,
      private_drive_upload_ms: driveUploadMs,
      total_image_stage_ms: Date.now() - sceneStartedAt,
      attempts: attemptsUsed,
      model: sceneBackgroundOnly ? "FLUX.2 Klein 4B (background-only, 576x1024)" : ((characterReferenceInputs.length || backgroundReferenceInput) ? "FLUX.2 Klein 4B" : "FLUX.1 schnell"),
      batch_concurrency: imageConcurrency,
      qc_model: acceptedReview.model || "unknown",
      measured_at: new Date().toISOString()
    };
    scene.drive_file_id = stored.drive_file_id;
    scene.drive_file_name = stored.drive_file_name;
    scene.image_role = acceptedFromSource
      ? (scene.image_role || "full_scene")
      : (sceneBackgroundOnly ? "background_only" : "full_scene");
    scene.image_status = "generated";
    scene.qc = {
      status: acceptedReview.review_mode === "structural_only" ? "deferred" : "passed",
      attempts: attemptsUsed, issues: [], confidence: acceptedReview.confidence,
      review_mode: acceptedReview.review_mode || "vision_ai",
      visual_review_skipped: acceptedReview.review_mode === "structural_only",
      deferred_reason: acceptedReview.review_mode === "structural_only" ? "preview_first_production" : null,
      checked_at: new Date().toISOString(),
      reviewer: acceptedReview.review_mode === "structural_only"
        ? "UNTRACED structural file validation; visual QC deferred"
        : "UNTRACED independent visual QC"
    };
    generated += 1;
    project.images.generated = generated;
    project.images.total = totalSceneCount;
    project.images.status = "generating";
    project.images.qc = {
      status: "in_progress", approved: generated, total: totalSceneCount,
      review_mode: scenes.some((item) => item.qc?.review_mode === "structural_only") ? "mixed_or_structural_only" : "vision_ai"
    };
    await sceneCheckpoint(scene);
    await reportImageProgress(
      "🟢 Scene " + scene.scene + "/" + totalSceneCount
      + " passed structural file validation and was saved privately to Google Drive. Visual QC is deferred for preview production."
      + " Timing: AI " + (imageGenerationMs / 1000).toFixed(1) + "s, QC "
      + (imageQcMs / 1000).toFixed(1) + "s, Drive " + (driveUploadMs / 1000).toFixed(1) + "s, total "
      + ((Date.now() - sceneStartedAt) / 1000).toFixed(1) + "s.");
    return { status: "scene_completed", scene: Number(scene.scene) };
    });
  } catch (error) {
    await progressQueue;
    project = await getProject(env, project.project_id) || project;
    scenes = [...(project.production?.scenes || [])].sort((a, b) => Number(a.scene) - Number(b.scene));
    generated = scenes.filter((scene) => imageCheckpointReady(scene)).length;
    project.images.generated = generated;
    project.images.total = totalSceneCount;
    project.images.batch_concurrency = imageConcurrency;
    if (batchPause) {
      if (!partialSceneMode) project.status = "images_generating";
      project.images.status = batchPause.status === "paused_daily_neuron_limit"
        ? "paused_daily_neuron_limit"
        : batchPause.status === "paused_daily_free_limit"
          ? "paused_daily_free_limit"
          : "generating";
      if (batchPause.status === "paused_daily_neuron_limit" && project.images.neuron_quota?.status !== "exhausted") {
        project.images.neuron_quota = {
          status: "exhausted", provider: "Cloudflare Workers AI",
          limit_neurons_per_day: 10000, reset_policy: "Cloudflare provider daily reset (00:00 UTC)",
          detected_at: new Date().toISOString()
        };
      }
      await saveProject(env, project);
      return { ...batchPause, generated, total: totalSceneCount };
    }
    await saveProject(env, project);
    throw error;
  }
  await progressQueue;
  const deferredResult = batchPause
    || batchResults.find((result) => result?.status === "paused_daily_neuron_limit")
    || batchResults.find((result) => result?.status === "paused_daily_free_limit")
    || batchResults.find((result) => result?.status?.startsWith("pending_") || result?.paused);
  project = await getProject(env, project.project_id) || project;
  scenes = [...(project.production?.scenes || [])].sort((a, b) => Number(a.scene) - Number(b.scene));
  generated = scenes.filter((scene) => imageCheckpointReady(scene)).length;
  project.images.generated = generated;
  project.images.total = totalSceneCount;
  project.images.batch_concurrency = imageConcurrency;
  if (deferredResult && partialSceneMode) {
    return { ...deferredResult, generated, total: totalSceneCount, scene_numbers: requestedSceneNumbers };
  }
  if (deferredResult) {
    project.status = "images_generating";
    project.images.status = deferredResult.status === "paused_daily_neuron_limit"
      ? "paused_daily_neuron_limit"
      : deferredResult.status === "paused_daily_free_limit"
        ? "paused_daily_free_limit"
        : "generating";
    if (deferredResult.status === "paused_daily_neuron_limit" && project.images.neuron_quota?.status !== "exhausted") {
      project.images.neuron_quota = {
        status: "exhausted", provider: "Cloudflare Workers AI",
        limit_neurons_per_day: 10000, reset_policy: "Cloudflare provider daily reset (00:00 UTC)",
        detected_at: new Date().toISOString()
      };
    }
    await saveProject(env, project);
    return { ...deferredResult, generated, total: totalSceneCount };
  }
  if (partialSceneMode) {
    const latestProject = await getProject(env, project.project_id);
    const latestScenes = latestProject?.production?.scenes || [];
    const readyScenes = requestedSceneNumbers.filter((sceneNo) =>
      imageCheckpointReady(latestScenes.find((scene) => Number(scene.scene) === sceneNo))
    );
    return {
      status: readyScenes.length === requestedSceneNumbers.length ? "scene_image_ready" : "scene_image_pending",
      scene_numbers: requestedSceneNumbers,
      ready_scenes: readyScenes,
      generated: latestScenes.filter((scene) => imageCheckpointReady(scene)).length,
      total: Number(latestProject?.production?.target_scene_count || latestScenes.length)
    };
  }

  project.images.status = "generating";
  await saveProject(env, project);

  const nextBatch = selectNextImageBatch(scenes, 1);
  if (nextBatch.length) {
    project.images.status = "generating";
    project.images.generated = generated;
    project.images.total = totalSceneCount;
    await saveProject(env, project);
    const nextScene = Number(nextBatch[0].scene);
    if (options.continueInline === true) {
      return {
        status: "image_batch_checkpointed", project_id: project.project_id,
        generated, total: totalSceneCount, continue_inline: true, next_scene: nextScene
      };
    }
    const continuation = {
      ...update,
      auto_approved_project: true,
      auto_image_resume: true
    };
    let queued = false;
    const continuationId = createImageResumeWorkflowId(
      project.project_id, nextScene, parentWorkflowId || update?.production_lock_owner || update?.update_id
    );
    try {
      const handoff = await createOrInspectWorkflow(env.TELEGRAM_WORKFLOW, continuationId, continuation);
      queued = handoff.queued;
      if (!queued) {
        console.error("Image continuation is not active; scheduled recovery will create a fresh workflow ID",
          project.project_id, nextScene, continuationId, handoff.status, handoff.error || "");
      }
    } catch (error) {
      console.error("Could not queue next image batch", project.project_id, nextScene, continuationId, error);
    }
    await updateProductionProgress(env, update,
      `🎨 Image checkpoint saved: ${generated}/${totalSceneCount}. Next batch starts at scene ${nextScene}; ${queued ? "continuation queued automatically" : "scheduled recovery will retry automatically"}.`);
    return { status: project.status, project_id: project.project_id, generated, total: totalSceneCount, queued, next_scene: nextScene };
  }

  project.images.status = "ready";
  project.images.generated = totalSceneCount;
  project.images.total = totalSceneCount;
  project.images.completed_at = new Date().toISOString();
  const structuralOnlyCount = scenes.filter((item) => item.qc?.review_mode === "structural_only").length;
  project.images.qc = {
    status: structuralOnlyCount ? "deferred" : "passed",
    ...(structuralOnlyCount ? { deferred_reason: "preview_first_production", completed: totalSceneCount } : { approved: totalSceneCount }),
    total: totalSceneCount,
    review_mode: structuralOnlyCount ? "visual_qc_deferred" : "vision_ai",
    structural_only_count: structuralOnlyCount,
    completed_at: new Date().toISOString()
  };
  project.status = "images_ready";
  await saveProject(env, project);
  await updateProductionProgress(env, update,
    `✅ All ${totalSceneCount} scene images passed basic file validation and are saved privately in Google Drive. Visual AI QC is disabled.`
    + " Next stage: cloud MP4 rendering and final video approval.");
  return { status: project.status, generated: totalSceneCount, total: totalSceneCount };
}

export async function handleRenderEvent(env, update) {
  const event = update?.auto_render_event || {};
  const projectId = String(event.project_id || "");
  const eventType = String(event.event || "");
  const eventId = String(event.event_id || "");
  if (!projectId || !eventId) return { skipped: true, reason: "invalid render event" };
  const project = await getProject(env, projectId);
  if (!project || String(project.owner_user_id || "") !== String(event.user_id || "")) {
    return { skipped: true, reason: "project owner mismatch" };
  }
  const now = new Date().toISOString();
  if (["cancelled", "cleanup_cancelled"].includes(String(project.status || ""))) {
    if (project.render?.job_id && project.render?.job_worker_id) {
      await finishStudioJob(env.DB, project.render.job_id, project.render.job_worker_id, "cancelled", {
        errorCode: "project_cancelled", error: "Late render event ignored because the project was cancelled."
      });
    }
    return { skipped: true, reason: "project_cancelled" };
  }
  if (eventType === "stage") {
    const stageEvent = normalizeRenderStageEvent(event);
    if (!stageEvent) return { skipped: true, reason: "invalid render department stage event" };
    const currentRenderStatus = String(project.render?.status || "");
    project.render = {
      ...(project.render || {}),
      ...(stageEvent.status === "running" && ["", "queued"].includes(currentRenderStatus) ? { status: "rendering" } : {}),
      pipeline_stages: updateRenderPipelineStages(project.render?.pipeline_stages, stageEvent, now),
      last_stage_event_id: eventId,
      last_stage_event_at: now
    };
    await saveProject(env, project);
    const scriptVersion = await createScriptVersion(
      project.files?.["scripts/narration.txt"] || project.script?.script || project.script?.content || ""
    );
    const checkpointStatus = stageEvent.status === "completed" ? "ready"
      : stageEvent.status === "failed" ? "failed" : "generating";
    await saveDepartmentCheckpoint(env.DB, {
      projectId: project.project_id, scriptVersion,
      department: stageEvent.department, taskKey: stageEvent.taskKey,
      status: checkpointStatus,
      payload: {
        stage: stageEvent.stage, status: stageEvent.status, aspect: stageEvent.aspect,
        updated_at: now, event_id: eventId, error: String(event.error || "").slice(0, 500)
      }
    });
    const labels = {
      animation_authoring: "Animation Department — scene, rig, camera आणि motion plan",
      animation_render: "Animation Department — 2D frame rendering",
      compositing: "Compositing Department — rendered video आणि narration mux",
      mastering: "Mastering Department — aspect ratio, brand card आणि encoding",
      final_qc: "Final QC Department — MP4 integrity आणि delivery validation"
    };
    const label = labels[stageEvent.stage];
    const aspectLabel = stageEvent.aspect === "all" ? "" : " (" + stageEvent.aspect + ")";
    const statusText = stageEvent.status === "running" ? "सुरू आहे"
      : stageEvent.status === "completed" ? "checkpoint पूर्ण"
      : "failed";
    const marker = stageEvent.status === "running" ? "🟡"
      : stageEvent.status === "completed" ? "🟢" : "🔴";
    const statusUpdate = {
      callback_query: { from: { id: Number(event.user_id) }, message: { chat: { id: Number(event.user_id) } } }
    };
    await updateProductionProgress(env, statusUpdate,
      marker + " " + label + aspectLabel + " — " + statusText + ".", project);
    return {
      processed: true, project_id: projectId, event: "stage",
      stage: stageEvent.stage, status: stageEvent.status, aspect: stageEvent.aspect
    };
  }
  if (!["completed", "failed"].includes(eventType)) return { skipped: true, reason: "invalid render event type" };
  if (project.production?.animation_auto_authoring?.enabled) {
    project.production.animation_auto_authoring = {
      ...project.production.animation_auto_authoring,
      status: eventType === "completed" ? "completed" : "failed",
      completed_at: eventType === "completed" ? now : undefined,
      last_error: eventType === "failed" ? String(event.error || "Render runner failed").slice(0, 500) : null
    };
  }
  project.render = {
    ...(project.render || {}),
    status: eventType === "completed" ? "delivered_for_approval" : "failed",
    last_event: eventType,
    last_event_id: eventId,
    last_event_at: now,
    ...(eventType === "completed" ? { event_completed_at: now } : { error: String(event.error || "Render runner reported a failure").slice(0, 500), failed_at: now })
  };
  if (eventType === "completed") project.status = "awaiting_video_approval";
  else project.status = "images_ready";
  await saveProject(env, project);
  if (project.render?.job_id && project.render?.job_worker_id) {
    await finishStudioJob(env.DB, project.render.job_id, project.render.job_worker_id,
      eventType === "completed" ? "succeeded" : "failed",
      eventType === "completed"
        ? { event_id: eventId, render_revision: project.render.revision || 1 }
        : { errorCode: "render_failed", error: String(event.error || "Render runner failed").slice(0, 500) }
    );
  }
  try {
    const scriptVersion = await createScriptVersion(project.files?.["scripts/narration.txt"]);
    await saveDepartmentCheckpoint(env.DB, {
      projectId: project.project_id, scriptVersion, department: "render",
      taskKey: "final-render-r" + String(project.render?.revision || 1),
      status: eventType === "completed" ? "ready" : "failed",
      payload: {
        render: project.render,
        project_status: project.status,
        event_id: eventId,
        event_type: eventType
      }
    });
  } catch (checkpointError) {
    console.warn("Render event department checkpoint could not be saved; aggregate project event remains persisted.",
      String(checkpointError?.message || checkpointError).slice(0, 240));
  }
  const chatId = Number(event.user_id);
  const statusUpdate = {
    callback_query: { from: { id: chatId }, message: { chat: { id: chatId } } }
  };
  const message = eventType === "completed"
    ? "🟢 Master Agent received the render-completed callback. The MP4 preview is ready for your approval; the next stage remains approval-gated."
    : "🔴 Master Agent received the render-failed callback. Reason: " + String(event.error || "Unknown render error").slice(0, 300);
  await updateProductionProgress(env, statusUpdate, message, project);
  return { processed: true, project_id: projectId, event: eventType };
}

export async function validateApprovedImagesQualityStage(env, update) {
  const context = await approvedProjectContext(env, update);
  if (!context) return { skipped: true, reason: "approved project not found" };
  const project = context.project;
  const scriptVersion = await createScriptVersion(project.files?.["scripts/narration.txt"]);
  if (!hasCompleteScenePrompts(project) || project.production?.scene_status !== "ready") {
    throw new Error("Image QC is blocked until Scene Agent completes every scene prompt.");
  }
  const scenes = project.production?.scenes || [];
  const pending = scenes.filter((scene) => !imageCheckpointReady(scene));
  if (pending.length) {
    await updateProductionProgress(env, update,
      "🟠 Scene image checkpoints are incomplete: " + (scenes.length - pending.length) + "/" + scenes.length + " files are structurally saved. Visual QC is deferred in preview-first mode.");
    await saveDepartmentCheckpoint(env.DB, {
      projectId: project.project_id, scriptVersion, department: "image_qc", taskKey: "scene-image-qc",
      status: "pending", payload: { approved: scenes.length - pending.length, total: scenes.length }
    });
    return { status: "pending", approved: scenes.length - pending.length, total: scenes.length };
  }
  const visualQcPending = scenes.some((scene) => scene.qc?.status === "deferred");
  context.project.images = {
    ...(context.project.images || {}), status: "ready",
    qc: { status: visualQcPending ? "deferred" : "passed",
      ...(visualQcPending ? { deferred_reason: "preview_first_production", completed: scenes.length } : { approved: scenes.length }),
      total: scenes.length, completed_at: new Date().toISOString() }
  };
  await saveProject(env, project);
  await saveDepartmentCheckpoint(env.DB, {
    projectId: project.project_id, scriptVersion, department: "image_qc", taskKey: "scene-image-qc",
    status: "ready",
    payload: {
      qc: project.images.qc,
      image_status: project.images.status,
      completed: scenes.length,
      approved: visualQcPending ? 0 : scenes.length
    }
  });
  return { status: visualQcPending ? "deferred" : "passed", approved: visualQcPending ? 0 : scenes.length, completed: scenes.length, total: scenes.length };
}

export function shouldBlockBackgroundOnlyRigGeneration(project, hasRigAssets = false) {
  // background_only constrains scene-image prompts, not the separate character
  // asset stage. Search/reuse existing assets first; generate only missing rigs.
  return false;
}

export function reuseStructurallyReadyCharacterPacksWithoutVisualQc(project) {
  if (!hasStructurallyReadyCharacterPacks(project)) return false;
  const generation = project.production.character_asset_generation || {};
  project.production.character_asset_generation = {
    ...generation,
    status: "ready",
    visual_qc_status: "deferred",
    visual_qc_deferred_reason: "user_requested_qc_skip",
    reused_existing_assets: true,
    preview_first_override_at: new Date().toISOString()
  };
  project.production.status = "character_assets_ready_preview";
  return true;
}

export async function dispatchApprovedRender(env, update) {
  const context = await approvedProjectContext(env, update);
  if (!context) return { skipped: true, reason: "approved project not found" };
  const { project, chatId } = context;
  const characterRecovery = await restoreCharacterAssetCheckpoints(env, project);
  const scriptVersion = characterRecovery.scriptVersion || await createScriptVersion(
    project.files?.["scripts/narration.txt"] || project.script?.script || project.script?.content || ""
  );
  const savedAnimation = await getDepartmentCheckpoint(env.DB, {
    projectId: project.project_id, scriptVersion, department: "animation", taskKey: "owned-animation-manifest"
  });
  if (savedAnimation?.status === "ready" && savedAnimation.payload?.animation_project?.scenes?.length) {
    project.production = { ...(project.production || {}),
      animation_project: savedAnimation.payload.animation_project,
      animation_drive_assets: savedAnimation.payload.animation_drive_assets || project.production?.animation_drive_assets || {}
    };
  }
  if (characterRecovery.restored > 0 || savedAnimation?.status === "ready") {
    await saveProject(env, project);
  }
  if (!hasCompleteScenePrompts(project) || project.production?.scene_status !== "ready") {
    throw new Error("Final render is blocked until every saved scene prompt is complete.");
  }
  if (shouldSkipRenderDispatch(project)) {
    return { skipped: true, status: project.status, render_status: project.render?.status || "unknown" };
  }
  // Repair the legacy false-positive state: a project was marked as awaiting
  // video approval even though no render was ever queued. Re-enter the render
  // gate using saved scene, voice, image and department checkpoints.
  if (project.status === "awaiting_video_approval") {
    const priorRenderStatus = String(project.render?.status || "");
    project.status = "images_ready";
    project.render = {
      ...(project.render || {}),
      // Preserve a failed status until dispatchAttempt is computed below;
      // this increments the idempotency key instead of reusing a failed job.
      status: priorRenderStatus === "failed" ? "failed" : "retrying",
      recovery_started_at: new Date().toISOString(),
      recovery_reason: "awaiting_video_approval_without_active_render"
    };
    await saveProject(env, project);
    await updateProductionProgress(env, update,
      "🛠️ Manager ने stale render state दुरुस्त केली. Saved assets पुन्हा generate न करता render पुन्हा सुरू करत आहे.");
  }
  if (project.status !== "images_ready") {
    return { skipped: true, status: project.status, reason: "waiting for free image quota or image generation completion" };
  }
  const unapprovedImages = (project.production?.scenes || []).filter((scene) => !imageCheckpointReady(scene));
  if (unapprovedImages.length) {
    const resumed = await generateApprovedImagesStage(env, update);
    return { status: "images_generating", image_checkpoint_pending: true, remaining: unapprovedImages.length, resumed };
  }
  const animationProject = project.production?.animation_project;
  const animationAssets = project.production?.animation_assets;
  const hasAnimationScenes = Array.isArray(animationProject?.scenes) && animationProject.scenes.length > 0;
  const hasRigAssets = animationAssets && typeof animationAssets === "object" && Object.keys(animationAssets).length > 0;
  const hasImageLessAnimation = hasAnimationScenes && animationProject.image_less_mode === true && !hasRigAssets;
  if (shouldBlockBackgroundOnlyRigGeneration(project, hasRigAssets)) {
    // Before blocking background-only render, resolve identity-matched complete
    // character packs already checkpointed by this same owner in prior projects.
    // This lookup only reuses existing Drive IDs; it never generates or overwrites assets.
    try {
      const userId = String(project.owner_user_id || "");
      const token = await deriveRenderUploadToken(env);
      const lookup = await handleCharacterLibraryResolve(new Request("https://worker/internal/character-library/resolve", {
        method: "POST",
        headers: { authorization: "Bearer " + token, "content-type": "application/json" },
        body: JSON.stringify({ project_id: String(project.project_id || ""), user_id: userId })
      }), env);
      const result = await lookup.json().catch(() => ({}));
      if (lookup.ok && result?.ok && result.character_assets) {
        project.production = {
          ...(project.production || {}),
          character_assets: result.character_assets,
          character_library: result.character_library || {
            status: "checked", reused_characters: result.reused_characters || 0,
            reused_complete_rigs: result.reused_complete_rigs || 0,
            checked_at: new Date().toISOString(), scope: "same_owner_private_drive_only"
          }
        };
        await saveProject(env, project);
        if (hasStructurallyReadyCharacterPacks(project)) {
          await updateProductionProgress(env, update,
            "♻️ Same-owner private Drive Character Library मधील existing complete rigs link केले. नवीन character PNG/rig generation नाही; Visual QC skip.");
        }
      }
    } catch (error) {
      console.error("Existing Character Library lookup before render failed", String(error?.message || error).slice(0, 240));
    }
  }
  if (shouldBlockBackgroundOnlyRigGeneration(project, hasRigAssets)) {
    project.render = {
      ...(project.render || {}),
      status: "blocked",
      runner: "owned-2d-animation",
      queue_reason: "Background-only mode is active. Automatic character reference/rig generation is disabled; verified reusable character rig packs must be linked from the private Drive asset library before animation can continue.",
      blocked_at: new Date().toISOString()
    };
    await saveProject(env, project);
    await updateProductionProgress(env, update,
      "🟠 Background images सुरक्षित आहेत. Background-only mode मुळे नवीन character PNG/rig generation थांबवले आहे. पुढे जाण्यासाठी Private Drive मधील existing verified rig packs project ला link करणे आवश्यक आहे; कोणतेही जुने assets पुन्हा generate किंवा overwrite केलेले नाहीत.");
    return { status: project.status, blocked: true, reason: "background_only_existing_rig_packs_required" };
  }
  if (!hasAnimationScenes || (!hasRigAssets && !hasImageLessAnimation)) {
    const bible = project.production?.character_bible;
    let characterStatus = project.production?.character_asset_generation?.status || "not_started";
    if (reuseStructurallyReadyCharacterPacksWithoutVisualQc(project)) {
      characterStatus = "ready";
      await saveProject(env, project);
      await updateProductionProgress(env, update,
        "♻️ Existing complete private Drive character rigs reused. Visual QC skipped as requested; no new character PNGs or rigs generated.");
    }
    if (!Array.isArray(bible?.characters) || !bible.characters.length) {
      project.render = {
        ...(project.render || {}),
        status: "blocked",
        runner: "owned-2d-animation",
        queue_reason: "The approved production pack has no saved Character Bible; character identities cannot be generated safely.",
        blocked_at: new Date().toISOString()
      };
      await saveProject(env, project);
      await updateProductionProgress(env, update,
        "🔴 2D animation is blocked: the approved Character Bible is missing. No slideshow fallback and no character images will be invented.");
      return { status: project.status, blocked: true, reason: "character_bible_missing" };
    }
    if (["manual_review", "awaiting_visual_qc"].includes(characterStatus)
        && hasStructurallyReadyCharacterPacks(project)) {
      // Preview-first exception: all private files and the manifest are complete,
      // so defer the visual-only decision without claiming a pass.
      project.production.character_asset_generation = {
        ...(project.production.character_asset_generation || {}),
        status: "ready",
        visual_qc_status: "deferred",
        visual_qc_deferred_reason: "preview_first_production",
        preview_first_override_at: new Date().toISOString()
      };
      project.production.status = "character_assets_ready_preview";
      characterStatus = "ready";
      await saveProject(env, project);
      await updateProductionProgress(env, update,
        "🟡 Rig files structurally complete आहेत. Visual QC सध्या deferred ठेवून preview animation सुरू करतोय; QC pass असा दावा नाही.");
    }
    if (characterStatus === "manual_review") {
      project.production.status = "character_assets_manual_review";
      project.render = {
        ...(project.render || {}),
        status: "blocked",
        runner: "independent-character-visual-qc",
        queue_reason: "The independent visual QC Supervisor could not confidently approve the generated character rig. Saved private Drive checkpoints are preserved; no automatic regeneration will run.",
        blocked_at: new Date().toISOString()
      };
      await saveProject(env, project);
      await updateProductionProgress(env, update,
        "🟠 Independent Character Visual QC ला rig मध्ये defects/uncertainty दिसली. सर्व generated files private Drive मध्ये सुरक्षित आहेत. Animation आणि automatic retry थांबवले आहेत; QC report तपासणे आवश्यक आहे.");
      return { status: project.status, blocked: true, reason: "character_asset_visual_qc_manual_review" };
    }
    if (characterStatus === "awaiting_visual_qc") {
      project.production.status = "character_assets_awaiting_visual_qc";
      project.render = {
        ...(project.render || {}),
        status: "blocked",
        runner: "independent-character-visual-qc",
        queue_reason: "Structural rig assets are checkpointed, but the independent visual QC Supervisor has not approved identity, anatomy, outfit consistency and joint alignment.",
        blocked_at: new Date().toISOString()
      };
      await saveProject(env, project);
      await updateProductionProgress(env, update,
        "🟠 16-part character rigs private Drive मध्ये structurally तयार आहेत. पण independent Visual QC Supervisor ने face identity, anatomy, outfit आणि joint alignment approve करेपर्यंत animation सुरू होणार नाही.");
      return { status: project.status, blocked: true, reason: "character_asset_visual_qc_pending" };
    }
    if (characterStatus === "ready") {
      const authoringQueuedAt = new Date().toISOString();
      if (project.production?.image_generation_mode === "background_only"
          && !hasStructurallyReadyCharacterPacks(project)) {
        project.production.render_engine_mode = "quota_free_procedural";
      }
      project.production.animation_auto_authoring = {
        enabled: true,
        status: "queued",
        schema_version: 1,
        provider: "owned_local_2d_engine",
        background_provider: "local_procedural_art",
        paid_services_allowed: false,
        slideshow_fallback: false,
        queued_at: authoringQueuedAt
      };
      project.production.status = "animation_authoring_queued";
      project.render = {
        ...(project.render || {}),
        status: "queued",
        runner: "UNTRACED automatic Telegram scene authoring + owned 2D renderer",
        queue_reason: "Structurally complete private character rigs are ready for preview; visual QC remains deferred. The free render runner will compile scene timing, character motion and separate procedural backgrounds locally.",
        queued_at: authoringQueuedAt
      };
      await saveProject(env, project);
      await updateProductionProgress(env, update,
        "🧩 Character rigs structurally ready आहेत; visual QC deferred. आता owned engine प्रत्येक scene साठी character placement, body motion, camera आणि स्वतंत्र local background तयार करून render करेल. Flow किंवा paid fallback नाही.");
    }
    if (characterStatus === "queued" || characterStatus === "generating" || characterStatus === "in_progress") {
      const generationRecord = project.production?.character_asset_generation || {};
      const lastProgressAt = Date.parse(generationRecord.updated_at || generationRecord.queued_at || "");
      const stale = !Number.isFinite(lastProgressAt) || Date.now() - lastProgressAt > 30 * 60 * 1000;
      if (!stale) {
        await sendText(env, chatId,
          "🧑‍🎨 Character Agent आधीपासून चालू आहे. /status वापरून private Drive checkpoints पाहू शकतोस; duplicate workflow सुरू केलेला नाही.");
        return { status: project.status, skipped: true, reason: "character_asset_generation_already_running" };
      }
      project.production.character_asset_generation = {
        ...generationRecord,
        status: "failed",
        last_error: "Previous character asset workflow made no checkpoint progress for 30 minutes; retry will resume saved private Drive assets.",
        retryable: true,
        stale_at: new Date().toISOString()
      };
      await saveProject(env, project);
      characterStatus = "failed";
    }

    if (characterStatus !== "ready") {
    const driveConnection = await env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?")
      .bind(String(project.owner_user_id)).first();
    if (!driveConnection) {
      project.production.character_asset_generation = {
        ...(project.production.character_asset_generation || {}),
        status: "blocked",
        reason: "private_google_drive_connection_missing"
      };
      await saveProject(env, project);
      await sendText(env, chatId,
        "🔴 Character asset generation सुरू होऊ शकत नाही: private Google Drive जोडलेला नाही. आधी /connectdrive पूर्ण कर; assets फक्त तुझ्या private Drive मध्ये save होतील. कोणतीही image Telegram वर पाठवली जाणार नाही.");
      return { status: project.status, blocked: true, reason: "private_drive_connection_missing" };
    }
    const githubToken = String(env.GITHUB_ACTIONS_TOKEN || "");
    const repository = String(env.GITHUB_REPOSITORY || "pratikpha202-del/untraced-ai-clipper");
    if (!githubToken) {
      project.production.character_asset_generation = {
        ...(project.production.character_asset_generation || {}),
        status: "blocked",
        reason: "GITHUB_ACTIONS_TOKEN missing"
      };
      await saveProject(env, project);
      await updateProductionProgress(env, update,
        "🔴 Character asset generation is blocked: Worker secret GITHUB_ACTIONS_TOKEN with Actions: write permission is missing. No paid service or slideshow fallback will be used.");
      return { status: project.status, blocked: true, reason: "github_actions_token_missing" };
    }

    const compactCharacterBible = {
      character_count: bible.characters.length,
      visual_style: String(bible.visual_style || ""),
      global_negative_prompt: String(bible.global_negative_prompt || ""),
      characters: bible.characters.map((character) => ({
        id: String(character.id || character.character_id || ""),
        character_id: String(character.character_id || character.id || ""),
        name: String(character.name || character.display_name || ""),
        display_name: String(character.display_name || character.name || ""),
        age_range: character.age_range || "",
        role: character.role || "",
        face_and_hair: character.face_and_hair || "",
        face: character.face || "",
        hair: character.hair || "",
        skin_description: character.skin_description || "",
        skin_tone: character.skin_tone || "",
        body_and_posture: character.body_and_posture || "",
        personality_and_expression: character.personality_and_expression || "",
        fixed_costume: character.fixed_costume || "",
        outfit: character.outfit || "",
        palette: character.palette || "",
        distinctive_details: character.distinctive_details || "",
        identity_anchors: character.identity_anchors || "",
        negative_constraints: character.negative_constraints || ""
      }))
    };
    const compactCharacterAssets = {};
    for (const [characterId, pack] of Object.entries(project.production?.character_assets || {})) {
      compactCharacterAssets[characterId] = {
        status: pack.status || "in_progress",
        reference: pack.reference ? {
          drive_file_id: pack.reference.drive_file_id,
          sha256: pack.reference.sha256,
          mime_type: pack.reference.mime_type
        } : null,
        rig_parts: Object.fromEntries(Object.entries(pack.rig_parts || {}).map(([partId, asset]) => [
          partId, { drive_file_id: asset.drive_file_id, sha256: asset.sha256, mime_type: asset.mime_type }
        ])),
        manifest: pack.manifest ? {
          drive_file_id: pack.manifest.drive_file_id,
          sha256: pack.manifest.sha256,
          mime_type: pack.manifest.mime_type
        } : null
      };
    }
    const compactProject = {
      project_id: project.project_id,
      owner_user_id: project.owner_user_id,
      script: { status: project.script?.status },
      images: { qc: { status: project.images?.qc?.status } },
      production: {
        character_bible: compactCharacterBible,
        character_assets: compactCharacterAssets,
        character_asset_generation: {
          status: characterStatus,
          character_count: bible.characters.length
        },
        scenes: (project.production?.scenes || []).map((scene) => ({
          scene: scene.scene,
          drive_file_id: scene.drive_file_id || null,
          qc: { status: scene.qc?.status || "pending" }
        }))
      }
    };
    const payloadJson = JSON.stringify({ project: compactProject });
    if (payloadJson.length > 60000) throw new Error("Character asset payload is too large for GitHub Actions dispatch.");

    const queuedAt = new Date().toISOString();
    project.production.character_asset_generation = {
      ...(project.production.character_asset_generation || {}),
      status: "queued",
      queued_at: queuedAt,
      character_count: bible.characters.length,
      provider: "Cloudflare Workers AI FLUX.2 Klein 4B",
      storage: "private_google_drive",
      paid_services_allowed: false,
      user_reference_required: false
    };
    project.production.status = "character_assets_queued";
    project.render = {
      ...(project.render || {}),
      status: "blocked",
      runner: "UNTRACED Character Asset Generation workflow",
      queue_reason: "Character references and transparent rig assets are being generated before animation scene authoring.",
      blocked_at: queuedAt
    };
    project.updated_at = queuedAt;
    const claimed = await env.DB.prepare(
      "UPDATE projects SET updated_at = ?, project_json = ? WHERE project_id = ? " +
      "AND json_extract(project_json, '$.script.status') = 'approved' " +
      "AND json_extract(project_json, '$.images.qc.status') IN ('passed', 'deferred') " +
      "AND COALESCE(json_extract(project_json, '$.production.character_asset_generation.status'), '') NOT IN ('queued', 'generating', 'in_progress', 'ready') " +
      "AND NOT EXISTS (SELECT 1 FROM json_each(json_extract(project_json, '$.production.scenes')) AS scene_item " +
      "WHERE COALESCE(json_extract(scene_item.value, '$.drive_file_id'), '') = '' " +
      "OR COALESCE(json_extract(scene_item.value, '$.qc.status'), '') NOT IN ('passed', 'deferred')) " +
      "RETURNING project_id"
    ).bind(queuedAt, JSON.stringify(project), project.project_id).first();
    if (!claimed?.project_id) {
      const latest = await getProject(env, project.project_id);
      const latestStatus = latest?.production?.character_asset_generation?.status || "unknown";
      await sendText(env, chatId,
        "⚪ Character asset workflow dispatch केला नाही. दुसरे job active आहे किंवा scene QC checkpoint बदलला आहे (current stage: " + latestStatus + "). /status तपास.");
      return { status: project.status, skipped: true, reason: "character_asset_stage_already_claimed_or_qc_changed" };
    }
    await updateProductionProgress(env, update,
      "🧑‍🎨 Character Agent queued: " + bible.characters.length + " unique characters. Each gets one canonical reference and 16 QC-checked rig PNGs, saved incrementally to private Drive. Existing scene images remain untouched.");

    try {
      const response = await fetch("https://api.github.com/repos/" + repository + "/actions/workflows/untraced-character-assets.yml/dispatches", {
        method: "POST",
        headers: {
          "accept": "application/vnd.github+json",
          "authorization": "Bearer " + githubToken,
          "x-github-api-version": "2022-11-28",
          "content-type": "application/json",
          "user-agent": "UNTRACED-Cloudflare-Worker"
        },
        body: JSON.stringify({
          ref: "main",
          inputs: { project_id: project.project_id, payload: payloadJson }
        })
      });
      if (!response.ok) {
        const detail = await response.text();
        throw new Error("Character asset workflow dispatch failed (" + response.status + "): " + detail.slice(0, 400));
      }
    } catch (error) {
      project.production.character_asset_generation = {
        ...(project.production.character_asset_generation || {}),
        status: "failed",
        last_error: String(error?.message || error).slice(0, 500),
        retryable: true
      };
      await saveProject(env, project);
      await updateProductionProgress(env, update,
        "🔴 Character asset workflow dispatch failed. Existing Drive files are preserved. Retry /render after checking GitHub Actions configuration.");
      return { status: project.status, blocked: true, reason: "character_asset_workflow_dispatch_failed" };
    }
    return { status: project.status, dispatched: true, stage: "character_assets", character_count: bible.characters.length };
    }
  }
  const youtubeConnection = project.content_mode === "reel_creator"
    ? null
    : await env.DB.prepare("SELECT user_id FROM youtube_publish_tokens WHERE user_id = ?").bind(String(project.owner_user_id)).first();
  const driveConnection = await env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?").bind(String(project.owner_user_id)).first();
  if ((project.content_mode !== "reel_creator" && !youtubeConnection) || !driveConnection) {
    const required = project.content_mode === "reel_creator"
      ? "Connect private Google Drive with /connectdrive, then approve the script again."
      : "Connect YouTube with /connectyoutube and private Google Drive with /connectdrive, then send /render to continue.";
    await sendText(env, chatId, "Before rendering: " + required + " Nothing is published during connection.");
    return { skipped: true, status: project.status, reason: "Required private Drive or YouTube connection missing" };
  }
  // Older /produce and /voice paths did not persist Telegram's audio file_id.
  // Repair the narration attachment before the D1 render queue attempts to download it.
  if (!project.voice?.file_id) {
    await updateProductionProgress(env, update, "🔧 Repairing the saved narration attachment for cloud rendering…");
    const narration = await generateNarrationAudio(env, project, (message) => updateProductionProgress(env, update, "🎙️ " + message));
    const sentAudio = await sendAudioFile(env, chatId, narration.audio, narration.filename, "UNTRACED narration | " + project.topic);
    const audioFileId = sentAudio?.audio?.file_id || sentAudio?.document?.file_id || null;
    if (!audioFileId) throw new Error("Telegram did not return a narration file_id; cloud rendering cannot continue.");
    project.voice = { ...(project.voice || {}), status: "ready", filename: narration.filename, file_id: audioFileId, file_unique_id: sentAudio?.audio?.file_unique_id || null, bytes: narration.bytes, parts: narration.parts, duration_seconds: narration.duration_seconds, provider: "Gemini TTS", voice: env.GEMINI_TTS_VOICE || "Kore" };
    await saveProject(env, project);
  }
  const githubToken = String(env.GITHUB_ACTIONS_TOKEN || "");
  const repository = String(env.GITHUB_REPOSITORY || "pratikpha202-del/untraced-ai-clipper");
  const refRow = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
  if (!refRow?.ref) throw new Error("Project approval reference is missing; cannot attach final-video approval buttons.");
  if (!githubToken) {
    project.render = {
      status: "blocked",
      runner: "GitHub Actions workflow_dispatch",
      queue_reason: "GITHUB_ACTIONS_TOKEN is missing from the Cloudflare Worker. Add a fine-grained GitHub token with Actions: write, then send /produce to dispatch rendering immediately.",
      blocked_at: new Date().toISOString()
    };
    await saveProject(env, project);
    await updateProductionProgress(env, update, "🔴 Rendering is blocked: add the Cloudflare Worker secret GITHUB_ACTIONS_TOKEN with GitHub Actions: write permission. After it is configured, send /produce to start rendering immediately. No 5-minute poller is used.");
    return { status: project.status, runner: "github-actions-token-required", blocked: true };
  }

  const renderRevision = Number(project.render?.revision || 1);
  const renderAspects = requiredRenderAspects(project);
  const dispatchAttempt = update?.auto_render_recovery === true
    ? Number(project.render?.dispatch_attempt || 0) + 1
    : project.render?.status === "failed"
      ? Number(project.render?.dispatch_attempt || 0) + 1
      : Math.max(1, Number(project.render?.dispatch_attempt || 1));
  const renderStudioType = project.content_mode === "reel_creator" ? "reels" : "story";
  const renderStage = project.content_mode === "reel_creator" ? "reel_creator_render" : "story_render";
  const renderWorkerId = "github-actions:" + renderStudioType + ":" + String(project.project_id);
  const renderJob = await enqueueStudioJob(env.DB, {
    projectId: project.project_id,
    ownerUserId: project.owner_user_id,
    studioType: renderStudioType,
    stage: renderStage,
    idempotencyKey: String(project.project_id) + ":" + renderStage + ":r" + renderRevision + ":a" + dispatchAttempt,
    payload: { revision: renderRevision, aspects: renderAspects, output_profile: project.output_profile || null }
  });
  if (!renderJob.created && ["queued", "running", "succeeded"].includes(String(renderJob.job.status))) {
    return { skipped: true, reason: "render_job_already_registered", job_id: renderJob.job.job_id, status: renderJob.job.status };
  }
  const startedRenderJob = await startStudioJob(env.DB, renderJob.job.job_id, renderWorkerId, 5400);
  if (!startedRenderJob) throw new Error("The render job could not acquire its project-specific worker lease.");
  project.render = {
    ...(project.render || {}),
    dispatch_attempt: dispatchAttempt,
    job_id: renderJob.job.job_id,
    job_worker_id: renderWorkerId,
    job_idempotency_key: renderJob.job.idempotency_key
  };
  await saveProject(env, project);
  const compactProject = {
    content_mode: project.content_mode || "",
    output_profile: project.output_profile || null,
    project_id: project.project_id,
    owner_user_id: project.owner_user_id,
    script_version: scriptVersion,
    topic: project.topic,
    script: { status: project.script?.status || "approved", language: project.script?.language || "English" },
    voice: {
      file_id: project.voice?.file_id,
      duration_seconds: project.voice?.duration_seconds || 0,
      character_dialogue: project.voice?.character_dialogue ? {
        status: project.voice.character_dialogue.status || "",
        provider: project.voice.character_dialogue.provider || "",
        drive_file_id: project.voice.character_dialogue.drive_file_id || "",
        sha256: project.voice.character_dialogue.sha256 || "",
        turns: project.voice.character_dialogue.turns || 0,
        duration_seconds: project.voice.character_dialogue.duration_seconds || 0
      } : null
    },
    flow: {
      animatic: project.flow?.animatic ? {
        runtime_seconds: project.flow.animatic.runtime_seconds || 0,
        tracks: {
          visual: (project.flow.animatic.tracks?.visual || []).map((item) => ({
            scene: item.scene, start_seconds: item.start_seconds, end_seconds: item.end_seconds
          }))
        }
      } : null
    },
    render: {
      revision: renderRevision,
      revision_feedback: project.render?.revision_feedback?.plan || null
    },
    production: {
      scenes: (project.production?.scenes || []).map((scene) => ({
        scene: scene.scene,
        drive_file_id: scene.drive_file_id || null,
        image_file_id: scene.image_file_id || null,
        qc: { status: scene.qc?.status || "pending" },
        image_role: scene.image_role || "",
        visual_description: String(scene.visual_description || scene.image_prompt || "").slice(0, 1000),
        narration_beat: scene.narration_beat || scene.narration_text || "",
        dialogues: (Array.isArray(scene.dialogues) ? scene.dialogues : []).slice(0, 4).map((line) => ({
          speaker_id: String(line.speaker_id || ""),
          speaker_name: String(line.speaker_name || ""),
          text: String(line.text || "").slice(0, 700),
          emotion: String(line.emotion || "neutral"),
          delivery: String(line.delivery || ""),
          lip_sync_required: line.lip_sync_required !== false
        })),
        action: scene.action || "",
        emotion: scene.emotion || "",
        camera: scene.camera || "",
        character_ids: Array.isArray(scene.character_ids) && scene.character_ids.length
          ? scene.character_ids : (scene.characters || []),
        duration_seconds: scene.duration_seconds,
        start_seconds: scene.start_seconds,
        end_seconds: scene.end_seconds,
        transition_in: scene.transition_in || "",
        continuity_notes: scene.continuity_notes || ""
      })),
      character_bible: project.production?.character_bible ? {
        visual_style: project.production.character_bible.visual_style || "",
        characters: (project.production.character_bible.characters || []).map((character) => ({
          id: character.id || character.character_id || "",
          character_id: character.character_id || character.id || "",
          name: character.name || character.display_name || "",
          description: character.description || "",
          role: character.role || "",
          face_and_hair: character.face_and_hair || "",
          body_and_posture: character.body_and_posture || "",
          fixed_costume: character.fixed_costume || "",
          distinctive_details: character.distinctive_details || "",
          face: character.face || "",
          hair: character.hair || "",
          skin_description: character.skin_description || "",
          outfit: character.outfit || "",
          palette: character.palette || "",
          identity_anchors: character.identity_anchors || "",
          voice_profile: {
            perceived_gender: character.voice_profile?.perceived_gender || "androgynous"
          }
        }))
      } : null,
      character_assets: Object.fromEntries(Object.entries(project.production?.character_assets || {}).map(([characterId, pack]) => [
        characterId,
        {
          status: pack.status || "in_progress",
          reference: pack.reference ? {
            drive_file_id: pack.reference.drive_file_id,
            sha256: pack.reference.sha256
          } : null,
          rig_parts: Object.fromEntries(Object.entries(pack.rig_parts || {}).map(([partId, asset]) => [
            partId, { drive_file_id: asset.drive_file_id, sha256: asset.sha256 }
          ])),
          manifest: pack.manifest ? {
            drive_file_id: pack.manifest.drive_file_id,
            sha256: pack.manifest.sha256
          } : null
        }
      ])),
      character_asset_generation: project.production?.character_asset_generation || {},
      animation_auto_authoring: project.production?.animation_auto_authoring || null,
      animation_required: true,
      animation_project: animationProject,
      animation_assets: animationAssets || {}
    }
  };
  const payload = {
    project: compactProject,
    chat_id: chatId,
    callback_ref: refRow.ref,
    aspects: renderAspects
  };
  const payloadJson = JSON.stringify(payload);
  // GitHub workflow_dispatch limits each input to 65,535 characters. Compress
  // the JSON first; scene metadata and Drive IDs are highly repetitive.
  const compressedStream = new Blob([payloadJson]).stream().pipeThrough(new CompressionStream("gzip"));
  const compressedBytes = new Uint8Array(await new Response(compressedStream).arrayBuffer());
  let compressedBinary = "";
  for (let offset = 0; offset < compressedBytes.length; offset += 0x8000) {
    compressedBinary += String.fromCharCode(...compressedBytes.subarray(offset, offset + 0x8000));
  }
  const dispatchPayload = "gzip-base64:" + btoa(compressedBinary);
  const dispatchInputs = {
    project_id: String(project.project_id || ""),
    user_id: String(project.owner_user_id || "")
  };
  const chunkSize = 60000;
  const chunkCount = Math.ceil(dispatchPayload.length / chunkSize);
  if (chunkCount > 10) {
    const message = "Compressed render payload exceeds the 10-part GitHub Actions dispatch capacity.";
    project.status = "images_ready";
    project.render = { ...(project.render || {}), status: "failed", error: message, failed_at: new Date().toISOString() };
    if (project.production?.animation_auto_authoring?.enabled) {
      project.production.animation_auto_authoring = {
        ...project.production.animation_auto_authoring, status: "failed", last_error: message
      };
    }
    await saveProject(env, project);
    await finishStudioJob(env.DB, renderJob.job.job_id, renderWorkerId, "failed", { errorCode: "payload_too_large", error: message });
    throw new Error(message);
  }
  for (let index = 0; index < chunkCount; index++) {
    dispatchInputs["payload_" + String(index + 1).padStart(2, "0")] =
      dispatchPayload.slice(index * chunkSize, (index + 1) * chunkSize);
  }
  project.status = "awaiting_video_approval";
  project.render = {
    ...(project.render || {}),
    status: "queued",
    revision: renderRevision,
    runner: "GitHub Actions free ephemeral runner + FFmpeg",
    queued_at: new Date().toISOString(),
    variants: Object.fromEntries(renderAspects.map((aspect) => [
      aspect, { ...(project.render?.variants?.[aspect] || {}), status: "pending", revision: renderRevision }
    ]))
  };
  await saveProject(env, project);
  // Telegram progress is telemetry, not a prerequisite for the render runner.
  // A stale/deleted status message must never strand a started Studio job before
  // the GitHub Actions dispatch is sent.
  try {
    await updateProductionProgress(env, update, "☁️ Render queued on the free UNTRACED cloud runner. I’ll send the final MP4 here for your approval.");
  } catch (error) {
    console.warn("Render progress update failed; continuing with runner dispatch", String(error?.message || error).slice(0, 240));
  }
  let response;
  try {
    response = await fetch("https://api.github.com/repos/" + repository + "/actions/workflows/untraced-free-render.yml/dispatches", {
      method: "POST",
      headers: {
        "accept": "application/vnd.github+json",
        "authorization": "Bearer " + githubToken,
        "x-github-api-version": "2022-11-28",
        "content-type": "application/json",
        "user-agent": "UNTRACED-Cloudflare-Worker"
      },
      body: JSON.stringify({ ref: "main", inputs: dispatchInputs })
    });
    if (!response.ok) {
      const detail = await response.text();
      throw new Error("GitHub Actions dispatch failed (" + response.status + "): " + detail.slice(0, 400));
    }
  } catch (error) {
    project.status = "images_ready";
    project.render = {
      ...(project.render || {}),
      status: "failed",
      error: String(error?.message || error).slice(0, 500),
      failed_at: new Date().toISOString()
    };
    await finishStudioJob(env.DB, renderJob.job.job_id, renderWorkerId, "failed", {
      errorCode: "github_actions_dispatch_failed",
      error: String(error?.message || error).slice(0, 500)
    });
    if (project.production?.animation_auto_authoring?.enabled) {
      project.production.animation_auto_authoring = {
        ...project.production.animation_auto_authoring,
        status: "failed",
        last_error: String(error?.message || error).slice(0, 500)
      };
    }
    await saveProject(env, project);
    throw error;
  }
  try {
    await updateProductionProgress(env, update, project.production?.animation_auto_authoring?.enabled
      ? "🎬 Owned 2D render started. The runner is compiling the saved story into character motion and separate local backgrounds, then rendering the MP4 for approval."
      : "☁️ Free cloud render started. The owned renderer is preparing the MP4 and sending it here for final approval.");
  } catch (error) {
    console.warn("Post-dispatch progress update failed; render runner remains active", String(error?.message || error).slice(0, 240));
  }
  return { status: project.status, runner: "github-actions", dispatched: true };
}

async function handleVideoRevisionFeedbackText(env, chatId, userId, text) {
  const projectId = await getLatestProject(env, userId);
  const project = projectId ? await getProject(env, projectId) : null;
  const request = project?.render?.feedback_request;
  if (!project || project.status !== "video_rejected" || request?.status !== "awaiting_text") return false;
  const feedback = String(text || "").trim();
  if (!feedback || feedback.startsWith("/") || feedback.length < 3) return false;
  request.status = "analyzing";
  request.feedback = feedback.slice(0, 5000);
  request.received_at = new Date().toISOString();
  await saveProject(env, project);
  await sendText(env, chatId, "🧠 Gemini is analyzing your rejection feedback and preparing scene-specific corrections…");
  try {
    const planResult = await generateWithFallback(env,
      "You are the UNTRACED Video Revision Analyst. Convert the user's rejection feedback into a precise correction plan for BOTH the 16:9 long video and 9:16 short video. Do not invent new story events. Return JSON only: {\"summary\":\"...\",\"scene_changes\":[{\"scene_id\":\"...\",\"visual_change\":\"...\",\"action_change\":\"...\",\"camera_change\":\"...\",\"timing_change\":\"...\"}],\"audio_changes\":[{\"scene_id\":\"...\",\"narration_or_dialogue\":\"...\",\"sync_change\":\"...\",\"music_sfx_change\":\"...\"}],\"global_checks\":[\"...\"]}. USER FEEDBACK:\n" + feedback +
      "\nAPPROVED STORY TOPIC: " + project.topic +
      "\nAPPROVED SCRIPT EXCERPT:\n" + String(project.script?.script || project.script?.content || "").slice(0, 7000),
      { jsonMode: true, maxOutputTokens: 2600 }
    );
    const plan = parseJson(planResult.text, "video revision plan");
    if (!plan || typeof plan.summary !== "string" || !Array.isArray(plan.scene_changes) ||
        !Array.isArray(plan.audio_changes) || !Array.isArray(plan.global_checks)) {
      throw new Error("Gemini returned an incomplete video revision plan.");
    }
    project.render.revision_feedback = { ...request, status: "plan_ready", plan, provider: planResult.provider };
    const hasAutomaticAuthoring = project.production?.animation_auto_authoring?.enabled === true
      && project.production?.character_asset_generation?.status === "ready";
    if (!project.production?.animation_project?.scenes?.length && hasAutomaticAuthoring) {
      const audioChanges = (Array.isArray(plan.audio_changes) ? plan.audio_changes : []).filter((item) => item && (
        String(item.narration_or_dialogue || "").trim()
        || String(item.sync_change || "").trim()
        || String(item.music_sfx_change || "").trim()
      ));
      if (audioChanges.length) {
        project.render.status = "revision_blocked";
        project.render.feedback_request = { ...request, status: "audio_revision_requires_voice_regeneration" };
        await saveProject(env, project);
        await sendText(env, chatId,
          "Visual correction plan saved, but it also requests narration/audio changes. I won't silently reuse the old voice track or claim audio was fixed. The voice-regeneration stage must be connected before this revision can be rendered.\n\nPlan: " + plan.summary);
        return true;
      }
      const nextRevision = Number(project.render.revision || 1) + 1;
      project.status = "images_ready";
      project.render.revision = nextRevision;
      project.render.status = "queued";
      project.render.feedback_request = null;
      project.render.regeneration = {
        status: "queued",
        revision: nextRevision,
        requested_at: new Date().toISOString(),
        reason: "gemini_feedback_revision",
        correction_summary: plan.summary,
        both_outputs_required: true
      };
      project.production.animation_auto_authoring = {
        ...project.production.animation_auto_authoring,
        status: "queued",
        revision: nextRevision
      };
      await saveProject(env, project);
      await sendText(env, chatId,
        "🧩 Visual feedback plan saved. The owned engine is rebuilding both 9:16 and 16:9 previews from the original approved scene checkpoints; character IDs and private rigs remain locked.\n\nPlan: " + plan.summary);
      const callbackRef = await env.DB.prepare(
        "SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1"
      ).bind(project.project_id).first();
      if (!callbackRef?.ref) {
        project.render.status = "revision_blocked";
        project.render.feedback_request = { ...request, status: "approval_callback_reference_missing" };
        await saveProject(env, project);
        await sendText(env, chatId,
          "Visual revision plan saved, but the original approval callback reference is missing. No render was dispatched; the saved scene and character checkpoints remain safe.");
        return true;
      }
      const revisionUpdate = {
        callback_query: {
          data: "approve:" + String(callbackRef.ref),
          from: { id: Number(userId) },
          message: { chat: { id: Number(chatId) }, message_id: Number(project.telegram_status?.message_id || 0) }
        }
      };
      await dispatchApprovedRender(env, revisionUpdate);
      return true;
    }
    if (!project.production?.animation_project?.scenes?.length) {
      project.render.status = "revision_blocked";
      project.render.feedback_request = { ...request, status: "saved_animation_manifest_missing" };
      await saveProject(env, project);
      await sendText(env, chatId,
        "Gemini prepared the correction plan, but automatic regeneration is blocked: this project has no saved animation manifest or ready automatic-authoring checkpoints. I saved your feedback and plan; no rebuilt video is claimed.\n\nPlan: " + plan.summary);
      return true;
    }
    const animation = project.production.animation_project;
    const revisedResult = await generateWithFallback(env,
      "You are the UNTRACED 2D Animation Director. Apply this correction plan to the supplied animation project. Return the COMPLETE revised JSON animation project only. Preserve the exact character IDs, character identity definitions, rig part IDs, asset paths, scene order, and total scene count. Change only scene visual descriptions, actions, sprite performance/keyframes, camera, transition and timing fields that the feedback requires. Do not alter unrelated scenes. Keep valid positive durations and valid JSON.\nCORRECTION PLAN:\n" + JSON.stringify(plan) +
      "\nCURRENT ANIMATION PROJECT:\n" + JSON.stringify(animation),
      { jsonMode: true, maxOutputTokens: 9000 }
    );
    const revised = parseJson(revisedResult.text, "revised animation project");
    if (!revised || !Array.isArray(revised.scenes) || revised.scenes.length !== animation.scenes.length ||
        JSON.stringify(Object.keys(revised.characters || {}).sort()) !== JSON.stringify(Object.keys(animation.characters || {}).sort())) {
      throw new Error("Revised animation project failed character/scene continuity validation.");
    }
    project.production.animation_project = revised;
    const nextRevision = Number(project.render.revision || 1) + 1;
    project.render.revision = nextRevision;
    project.render.status = "queued";
    project.render.feedback_request = null;
    project.render.regeneration = {
      status: "queued",
      revision: nextRevision,
      requested_at: new Date().toISOString(),
      reason: "gemini_feedback_revision",
      correction_summary: plan.summary,
      both_outputs_required: true
    };
    project.render.variants = {
      "9:16": { status: "pending", revision: nextRevision },
      "16:9": { status: "pending", revision: nextRevision },
      "4:5": { status: "private_only", revision: nextRevision }
    };
    project.status = "images_ready";
    await saveProject(env, project);
    const refRow = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
    if (!refRow?.ref) throw new Error("Project approval reference is missing; cannot queue the new revision.");
    const revisionUpdate = {
      auto_approved_project: true,
      auto_video_revision: true,
      callback_query: { from: { id: Number(userId) }, message: { chat: { id: chatId } }, data: "approve:" + refRow.ref }
    };
    await env.TELEGRAM_WORKFLOW.create({
      id: "video-revision-" + project.project_id + "-" + nextRevision,
      params: { update: revisionUpdate }
    });
    await sendText(env, chatId,
      "✅ Gemini correction plan applied. Both videos are being rebuilt as revision " + nextRevision +
      " (Long 16:9 + Short 9:16). Previous approvals are invalidated. You must approve each new video separately.\n\n" + plan.summary);
  } catch (error) {
    project.render.feedback_request = { ...request, status: "failed", error: String(error?.message || error).slice(0, 500) };
    project.render.status = "revision_failed";
    await saveProject(env, project);
    await sendText(env, chatId, "Video revision could not be completed: " + String(error?.message || error).slice(0, 450) + ". Your rejection feedback is saved; nothing will be published.");
  }
  return true;
}


async function handleBotDiagnosticsCommand(env, chatId, userId, command) {
  if (!["/health", "/errors", "/diagnose", "/bothelp"].includes(command)) return false;
  if (command === "/bothelp") {
    await sendText(env, chatId, [
      "🛠️ UNTRACED BOT DIAGNOSTICS",
      "/status — current project progress",
      "/health — Telegram, database, workflow and AI-provider health",
      "/errors — latest saved project/provider errors",
      "/diagnose — combined health and error report",
      "/bothelp — this command list",
      "Diagnostics are read-only; they do not restart jobs or change saved checkpoints."
    ].join("\n"));
    return true;
  }

  const lines = ["🛠️ UNTRACED BOT DIAGNOSTICS"];
  let project = null;
  try {
    const projectId = await getLatestProject(env, userId);
    project = projectId ? await getProject(env, projectId) : null;
  } catch (error) {
    lines.push("🔴 Project database lookup: FAILED — " + String(error?.message || error).slice(0, 220));
  }

  if (command !== "/errors") {
    try {
      await env.DB.prepare("SELECT 1 AS ok").first();
      lines.push("✅ D1 database: connected");
    } catch (error) {
      lines.push("🔴 D1 database: FAILED — " + String(error?.message || error).slice(0, 180));
    }
    lines.push(env.TELEGRAM_WORKFLOW ? "✅ Durable Workflow binding: available" : "🔴 Durable Workflow binding: missing");
    try {
      const me = await telegram(env, "getMe", {}, 12000);
      lines.push("✅ Telegram API: connected as @" + String(me?.username || "bot"));
    } catch (error) {
      lines.push("🔴 Telegram API: FAILED — " + String(error?.message || error).slice(0, 180));
    }
    try {
      const providers = await env.DB.prepare(
        "SELECT provider, cooldown_until, last_error FROM ai_provider_health ORDER BY provider"
      ).all();
      const rows = providers.results || [];
      if (!rows.length) lines.push("🟡 AI provider health: no provider health records yet");
      for (const row of rows) {
        const cooling = row.cooldown_until && Date.parse(row.cooldown_until) > Date.now();
        lines.push((cooling ? "🟡 " : "✅ ") + "AI " + row.provider + ": " +
          (cooling ? "cooldown until " + row.cooldown_until : "available") +
          (row.last_error ? " | last error: " + String(row.last_error).slice(0, 140) : ""));
      }
    } catch (error) {
      lines.push("🟠 AI provider health lookup unavailable — " + String(error?.message || error).slice(0, 160));
    }
  }

  if (command !== "/health") {
    if (!project) {
      lines.push("ℹ️ Saved project error: no project found for this Telegram account.");
    } else {
      const production = project.production || {};
      const render = project.render || {};
      const failure = project.last_production_error || production.last_error ||
        (render.status === "failed" ? { stage: "Video render", message: render.error || "Render failed" } : null);
      lines.push("Project: " + String(project.topic || project.project_id));
      lines.push("Stage: " + String(project.status || "unknown"));
      lines.push(failure
        ? "🔴 LAST SAVED ERROR — " + String(failure.stage || "Production") + ": " + String(failure.message || failure.error || "Unknown error").slice(0, 700)
        : "✅ No saved production error on the latest project.");
      if (production.character_asset_generation?.last_error) {
        lines.push("Character Agent: " + String(production.character_asset_generation.last_error).slice(0, 350));
      }
      if (production.scene_error) lines.push("Scene Agent: " + String(production.scene_error).slice(0, 350));
      if (render.error) lines.push("Render: " + String(render.error).slice(0, 350));
      const statusAt = project.telegram_status?.updated_at;
      if (statusAt) lines.push("Last progress heartbeat: " + statusAt);
    }
  }
  lines.push("", "Read-only diagnostics: no project, media, approvals or checkpoints were changed.");
  await sendText(env, chatId, lines.join("\n").slice(0, 3900));
  return true;
}


async function queueCharacterRigGeneration(env, chatId, userId) {
  const projectId = await getLatestProject(env, userId);
  const project = projectId ? await getProject(env, projectId) : null;
  if (!project || project.status !== "images_ready" || project.script?.status !== "approved") {
    await sendText(env, chatId, "Rig generation थांबवले: approved images_ready project सापडला नाही. /status तपास.");
    return;
  }
  const scenes = Array.isArray(project.production?.scenes) ? project.production.scenes : [];
  if (!scenes.length || !["passed", "deferred"].includes(project.images?.qc?.status) ||
      scenes.some((scene) => !imageCheckpointReady(scene))) {
    await sendText(env, chatId, "Rig generation थांबवले: सर्व scene images चे structural checkpoints private Drive मध्ये पूर्ण नाहीत. Scene images बदललेल्या नाहीत.");
    return;
  }
  const generation = project.production?.character_asset_generation || {};
  if (!["manual_review", "failed"].includes(String(generation.status || ""))) {
    await sendText(env, chatId, "Rig generation सुरू केले नाही. Character stage: " + String(generation.status || "unknown") + ". Active job असेल तर duplicate job पाठवणार नाही.");
    return;
  }
  const bible = project.production?.character_bible || {};
  const characters = Array.isArray(bible.characters) ? bible.characters : [];
  if (!characters.length) {
    await sendText(env, chatId, "Rig generation blocked: saved Character Bible missing आहे.");
    return;
  }
  const drive = await env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?").bind(String(userId)).first();
  if (!drive) {
    await sendText(env, chatId, "Private Google Drive connection missing. आधी /connectdrive पूर्ण कर.");
    return;
  }
  const githubToken = String(env.GITHUB_ACTIONS_TOKEN || "");
  if (!githubToken) {
    await sendText(env, chatId, "Rig generation blocked: Worker secret GITHUB_ACTIONS_TOKEN (Actions: write) missing. Paid fallback नाही.");
    return;
  }
  const compactBible = {
    character_count: characters.length,
    visual_style: String(bible.visual_style || ""),
    global_negative_prompt: String(bible.global_negative_prompt || ""),
    characters: characters.map((character) => ({
      id: String(character.id || character.character_id || ""),
      character_id: String(character.character_id || character.id || ""),
      name: String(character.name || character.display_name || ""),
      display_name: String(character.display_name || character.name || ""),
      age_range: character.age_range || "",
      role: character.role || "",
      face_and_hair: character.face_and_hair || "",
      face: character.face || "",
      hair: character.hair || "",
      skin_description: character.skin_description || "",
      skin_tone: character.skin_tone || "",
      body_and_posture: character.body_and_posture || "",
      personality_and_expression: character.personality_and_expression || "",
      fixed_costume: character.fixed_costume || "",
      outfit: character.outfit || "",
      palette: character.palette || "",
      distinctive_details: character.distinctive_details || "",
      identity_anchors: character.identity_anchors || "",
      negative_constraints: character.negative_constraints || ""
    }))
  };
  const compactAssets = {};
  for (const [characterId, pack] of Object.entries(project.production?.character_assets || {})) {
    compactAssets[characterId] = {
      status: pack.status || "in_progress",
      reference: pack.reference ? {
        drive_file_id: pack.reference.drive_file_id,
        sha256: pack.reference.sha256,
        mime_type: pack.reference.mime_type
      } : null,
      rig_parts: Object.fromEntries(Object.entries(pack.rig_parts || {}).map(([partId, asset]) => [
        partId, { drive_file_id: asset.drive_file_id, sha256: asset.sha256, mime_type: asset.mime_type }
      ])),
      manifest: pack.manifest ? {
        drive_file_id: pack.manifest.drive_file_id,
        sha256: pack.manifest.sha256,
        mime_type: pack.manifest.mime_type
      } : null
    };
  }
  const compactProject = {
    project_id: project.project_id,
    owner_user_id: project.owner_user_id,
    script: { status: "approved" },
    images: { qc: { status: "passed" } },
    production: {
      character_bible: compactBible,
      character_assets: compactAssets,
      character_asset_generation: { ...generation, status: "manual_review", character_count: characters.length },
      scenes: scenes.map((scene) => ({
        scene: scene.scene, drive_file_id: scene.drive_file_id, qc: { status: "passed" }
      }))
    }
  };
  const payloadJson = JSON.stringify({ project: compactProject, generation_mode: "resume_missing_and_qc_corrections" });
  if (payloadJson.length > 60000) {
    await sendText(env, chatId, "Rig generation blocked: saved project payload exceeds safe dispatch limit.");
    return;
  }
  const now = new Date().toISOString();
  const updatedProject = {
    ...project,
    production: {
      ...project.production,
      status: "character_assets_queued",
      character_asset_generation: {
        ...generation, status: "queued", queued_at: now, updated_at: now,
        retryable: true, generation_mode: "resume_missing_and_qc_corrections",
        paid_services_allowed: false, storage: "private_google_drive"
      }
    },
    render: {
      ...(project.render || {}),
      status: "blocked",
      runner: "UNTRACED Character Asset Generation workflow",
      queue_reason: "Rig generation/resume is running. Video rendering remains blocked until every character rig passes independent QC.",
      blocked_at: now
    },
    updated_at: now
  };
  const claim = await env.DB.prepare(
    "UPDATE projects SET updated_at = ?, project_json = ? WHERE project_id = ? " +
    "AND json_extract(project_json, '$.script.status') = 'approved' " +
    "AND json_extract(project_json, '$.images.qc.status') IN ('passed', 'deferred') " +
    "AND json_extract(project_json, '$.production.character_asset_generation.status') IN ('manual_review', 'failed') " +
    "AND NOT EXISTS (SELECT 1 FROM json_each(json_extract(project_json, '$.production.scenes')) AS scene_item " +
    "WHERE COALESCE(json_extract(scene_item.value, '$.drive_file_id'), '') = '' " +
    "OR COALESCE(json_extract(scene_item.value, '$.qc.status'), '') NOT IN ('passed', 'deferred')) " +
    "RETURNING project_id"
  ).bind(now, JSON.stringify(updatedProject), project.project_id).first();
  if (!claim?.project_id) {
    await sendText(env, chatId, "Rig generation queue झाला नाही: project status बदलला आहे किंवा दुसरी process active आहे. Duplicate job पाठवलेला नाही.");
    return;
  }
  try {
    const response = await fetch("https://api.github.com/repos/" + String(env.GITHUB_REPOSITORY || "pratikpha202-del/untraced-ai-clipper") + "/actions/workflows/untraced-character-assets.yml/dispatches", {
      method: "POST",
      headers: {
        "accept": "application/vnd.github+json",
        "authorization": "Bearer " + githubToken,
        "x-github-api-version": "2022-11-28",
        "content-type": "application/json",
        "user-agent": "UNTRACED-Cloudflare-Worker"
      },
      body: JSON.stringify({ ref: "main", inputs: { project_id: project.project_id, payload: payloadJson } })
    });
    if (!response.ok) throw new Error("GitHub Actions dispatch failed (" + response.status + "): " + (await response.text()).slice(0, 300));
    await sendText(env, chatId,
      "🧩 Actual rig generation/resume queue झाला. Missing reference/rig parts generate होतील; valid saved Drive checkpoints reuse होतील आणि QC corrections असतील तर targeted parts regenerate होतील. 69 scene images untouched. Rig QC pass होईपर्यंत video render blocked राहील. /status तपास.");
  } catch (error) {
    const latest = await getProject(env, project.project_id);
    if (latest) {
      latest.production = {
        ...(latest.production || {}),
        character_asset_generation: {
          ...(latest.production?.character_asset_generation || generation),
          status: "failed", retryable: true,
          last_error: String(error?.message || error).slice(0, 500)
        }
      };
      await saveProject(env, latest);
    }
    await sendText(env, chatId, "Rig generation dispatch failed. Saved Drive checkpoints untouched. " + String(error?.message || error).slice(0, 220));
  }
}

async function handleMessage(env, update) {
  const message = update.message;
  const chat = message?.chat || {};
  const sender = message?.from || {};
  const chatId = Number(chat.id);
  const userId = String(sender.id || "");
  if (await handleReelSwapperUpdate(env, message, userId)) return;
  if (!chatId || !userId || chat.type !== "private") return;
  const text = String(message.text || "").trim();
  const photo = Array.isArray(message.photo) && message.photo.length ? message.photo[message.photo.length - 1] : null;
  const document = message.document && /^image\/(png|jpeg|webp)$/i.test(String(message.document.mime_type || "")) ? message.document : null;
  const flowImage = photo || document;
  if (flowImage) {
    if (!isAdmin(env, userId)) { await sendText(env, chatId, "Google Flow image import is available to the studio admin only."); return; }
    const caption = String(message.caption || "");
    const sceneMatch = caption.match(/\bscene\s*[_# -]?0*(\d+)\b/i) || caption.match(/\b0*(\d+)\b/);
    if (!sceneMatch) { await sendText(env, chatId, "Image received nahi. Flow madhun image Telegram la pathavtana caption madhye 'Scene 3' asa scene number taka."); return; }
    const sceneNumber = Number(sceneMatch[1]);
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project || !["images_generating", "flow_assets_pending", "voice_ready", "production_pack_ready"].includes(String(project.status || ""))) {
      await sendText(env, chatId, "Flow import sathi approved project image stage madhye asava. Current status: " + String(project?.status || "no project") + ". Existing files untouched.");
      return;
    }
    const drive = await env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?").bind(userId).first();
    if (!drive) { await sendText(env, chatId, "Private Google Drive connect nahi. /connectdrive complete kar, mag hech Flow image parat pathav."); return; }
    const scenes = Array.isArray(project.production?.scenes) ? project.production.scenes : [];
    const scene = scenes.find((item) => Number(item.scene) === sceneNumber);
    if (!scene) { await sendText(env, chatId, "Scene " + sceneNumber + " ya project madhye nahi. /prompts madhun exact scene numbers bagh."); return; }
    if (scene.drive_file_id) { await sendText(env, chatId, "Scene " + sceneNumber + " already private Drive madhye saved aahe. Existing checkpoint overwrite kela nahi."); return; }
    if (scene.image_file_id && String(scene.image_file_id) !== String(flowImage.file_id)) {
      await sendText(env, chatId, "Scene " + sceneNumber + " sathi dusri source image already saved aahe. Existing image overwrite keli nahi."); return;
    }
    scene.image_file_id = String(flowImage.file_id);
    scene.image_status = "flow_source_received";
    scene.source_image_checkpoint = {
      type: "telegram", image_file_id: String(flowImage.file_id),
      provider: "google_flow", received_at: new Date().toISOString()
    };
    project.status = "images_generating";
    project.images = { ...(project.images || {}), status: "generating", source: "google_flow", provider: "google_flow" };
    project.production = { ...(project.production || {}), image_provider: "google_flow", image_generation_mode: "flow_import_only" };
    await saveProject(env, project);
    const readyForImport = scenes.every((item) => item.drive_file_id || item.image_file_id);
    if (!readyForImport) {
      const received = scenes.filter((item) => item.drive_file_id || item.image_file_id).length;
      await sendText(env, chatId, "🟢 Google Flow Scene " + sceneNumber + " received. " + received + "/" + scenes.length + " scene images collected. Existing Drive checkpoints preserved. Remaining images sुद्धा 'Scene N' caption ne pathav; saglya aalyavar UNTRACED automatic Drive import + render continuation suru karel.");
      return;
    }
    const refRow = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
    if (!refRow?.ref) { await sendText(env, chatId, "All Flow images received, pan approval reference missing aahe. Files preserved; render auto-start zala nahi."); return; }
    const workflowId = "flow-import-" + String(project.project_id).slice(-28) + "-" + crypto.randomUUID().slice(0, 12);
    try {
      await env.TELEGRAM_WORKFLOW.create({ id: workflowId, params: { update: {
        callback_query: { from: { id: Number(userId) }, message: { chat: { id: chatId } }, data: "approve:" + refRow.ref },
        auto_approved_project: true, auto_image_resume: true, flow_import_only: true
      } } });
      await sendText(env, chatId, "🟢 ALL " + scenes.length + " FLOW SCENE IMAGES RECEIVED. UNTRACED ata tyach images private Google Drive madhye checkpoint karun render stage la pathavel. Existing images overwrite honar nahi; visual QC deferred aahe.");
    } catch (error) {
      await sendText(env, chatId, "Flow images preserved in Telegram checkpoints, pan Drive import workflow queue zala nahi: " + String(error?.message || error).slice(0, 220));
    }
    return;
  }
  if (!text) return;
  const command = text.split(/\s+/, 1)[0].split("@", 1)[0].toLowerCase();
  const admin = isAdmin(env, userId);
  if (admin && await handleAdminAccessCommand(env, chatId, text, command)) return;

  if (command === "/clean" || command === "/clear") {
    if (!admin) { await sendText(env, chatId, "This command is available to the Admin only."); return; }
    if (update.message?.chat?.type !== "private" || String(chatId) !== String(userId)) {
      await sendText(env, chatId, "For safety, run /clean or /clear only in the Admin private chat."); return;
    }
    try {
      const preview = await prepareAdminCleanup(env.DB, userId, chatId);
      const warning = preview.active_publish_count
        ? "\n\n⚠️ " + preview.active_publish_count + " upload(s) have an unknown/in-flight status. Cleanup will be blocked until their remote status is verified."
        : "";
      await sendText(env, chatId,
        "🧹 UNTRACED SAFE CLEANUP PREVIEW\n" +
        "Projects to clear: " + preview.project_count + "\n" +
        "Temporary demo jobs: " + preview.demo_job_count + "\n" +
        "News/Deep drafts to clear: " + Number(preview.commentary_project_count || 0) + "\n" +
        "Saved Telegram setup states to clear: " + Number(preview.wizard_state_count || 0) + "\n" +
        "Reusable character asset sets to preserve: " + preview.protected_assets + "\n" +
        "OAuth tokens, Drive/YouTube/Meta connections and bot access: PRESERVED\n" +
        "Published upload history: PRESERVED\n" + warning +
        "\nConfirming will cancel active projects and stop Studio GitHub Actions + Cloudflare Workflows.\n" +
        "This confirmation expires in 5 minutes. Nothing has been cleared yet.",
        { inline_keyboard: [[{ text: "Confirm clean", callback_data: "clean_confirm:" + preview.token }], [{ text: "Cancel", callback_data: "clean_cancel:" + preview.token }]] }
      );
    } catch (error) {
      await sendText(env, chatId, "Cleanup preview failed safely. Nothing was cleared. " + String(error?.message || error).slice(0, 250));
    }
    return;
  }
  if (await handleVideoRevisionFeedbackText(env, chatId, userId, text)) return;

  // /status is a read-only diagnostic and must remain available even when social access is pending.
  if (!admin && command !== "/status") {
    const access = await ensureUserAccess(env, userId);
    if (!canUseBot(access)) {
      if (command === "/requestapproval") {
        await submitAdminApprovalRequest(env, chatId, sender);
        return;
      }
      await sendAccessNotice(env, chatId, userId,
        command === "/start" ? "" : "Your Bot access is not active yet. Complete the social tasks or request Admin approval.");
      return;
    }
  }

  if (command === "/trends") {
    if (!admin) {
      await sendText(env, chatId, "Daily India Trend Radar is available to the studio admin only.");
      return;
    }
    const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit"
    }).formatToParts(new Date()).map((part) => [part.type, part.value]));
    await runDailyIndiaTrendScan(env, parts.year + "-" + parts.month + "-" + parts.day);
    return;
  }
  if (command === "/news" || command === "/deep") {
    const request = parseCommentaryCommand(text);
    if (!request || request.error) {
      await sendText(env, chatId, request?.error || "Usage: /news topic | optional source notes OR /deep topic | optional source notes");
      return;
    }
    const setupKey = "commentary-setup:" + userId;
    const state = { kind: "commentary", step: "language", mode: request.mode, topic: request.topic, sourceNotes: request.sourceNotes || "", chat_id: chatId };
    await env.DB.prepare("INSERT INTO telegram_wizard_states (user_id, state_json, updated_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at")
      .bind(setupKey, JSON.stringify(state), new Date().toISOString()).run();
    await sendText(env, chatId, "📝 UNTRACED " + request.mode.toUpperCase() + " SETUP\nTopic: " + request.topic + "\n\n1/2 — भाषा निवडा / Choose language:", {
      inline_keyboard: [[
        { text: "मराठी", callback_data: "commentary_setup:language:Marathi" },
        { text: "हिन्दी", callback_data: "commentary_setup:language:Hindi" },
        { text: "English", callback_data: "commentary_setup:language:English" }
      ]]
    });
    return;
  }
  if (command === "/approve") {
    const row = await env.DB.prepare(
      "SELECT project_id, mode, topic FROM commentary_projects WHERE user_id = ? AND status = 'awaiting_approval' ORDER BY created_at DESC LIMIT 1"
    ).bind(userId).first();
    if (!row) {
      await sendText(env, chatId, "No pending News/Deep script found. Send /news or /deep first.");
      return;
    }
    const now = new Date().toISOString();
    const result = await env.DB.prepare(
      "UPDATE commentary_projects SET status = 'approved', progress_percent = 10, stage = 'render_dispatch_not_connected', last_error = NULL, updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'awaiting_approval'"
    ).bind(now, row.project_id, userId).run();
    if (!Number(result?.meta?.changes || 0)) {
      await sendText(env, chatId, "This script was already reviewed or is no longer pending.");
      return;
    }
    await sendText(env, chatId,
      "✅ SCRIPT APPROVED\nMode: " + row.mode + "\nTopic: " + row.topic +
      "\nProject: " + row.project_id +
      "\nSaved safely. CPU render dispatch is the next implementation stage; no video is claimed as rendered yet."
    );
    return;
  }
  if (command === "/demo") {
    const jobId = crypto.randomUUID();
    try {
      await env.DB.prepare(
        "INSERT INTO demo_jobs (id, chat_id, status, created_at) VALUES (?, ?, 'queued', ?)"
      ).bind(jobId, String(chatId), new Date().toISOString()).run();
      await sendText(env, chatId,
        "🎬 UNTRACED 2D DEMO\nYour offline demo is in the free render queue. GitHub Actions will pick it up automatically and send the MP4 directly here. No publishing, no extra token setup."
      );
    } catch (error) {
      await sendText(env, chatId, "Demo could not be queued. " + String(error?.message || error).slice(0, 300));
    }
    return;
  }
  if (command === "/rig") { await queueCharacterRigGeneration(env, chatId, userId); return; }
  if (command === "/newsrender") {
    const row = await env.DB.prepare(
      "SELECT project_id, mode, topic, source_notes, language, duration_seconds, script, status, stage FROM commentary_projects WHERE user_id = ? AND mode = 'news' AND (status IN ('approved','failed') OR (status = 'render_queued' AND stage = 'news_render_queued')) ORDER BY updated_at DESC LIMIT 1"
    ).bind(userId).first();
    if (!row) {
      await sendText(env, chatId, "No approved News project is ready to resume. Approve a News script first.");
      return;
    }
    let newsJob = null;
    const newsWorkerId = "github-actions:news:" + String(row.project_id);
    try {
      const claimed = await env.DB.prepare(
        "UPDATE commentary_projects SET status = 'render_queued', progress_percent = 12, stage = 'news_render_dispatching', last_error = NULL, updated_at = ? WHERE project_id = ? AND (status IN ('approved','failed') OR (status = 'render_queued' AND stage = 'news_render_queued'))"
      ).bind(new Date().toISOString(), row.project_id).run();
      if (!Number(claimed?.meta?.changes || 0)) throw new Error("News project is already queued or running.");
      newsJob = await enqueueStudioJob(env.DB, {
        projectId: row.project_id, ownerUserId: String(userId), studioType: "news", stage: "news_render",
        idempotencyKey: String(row.project_id) + ":news_render:" + crypto.randomUUID(),
        payload: { language: row.language || "Marathi", duration_seconds: Number(row.duration_seconds || 40) }
      });
      const startedNewsJob = await startStudioJob(env.DB, newsJob.job.job_id, newsWorkerId, 5400);
      if (!startedNewsJob) throw new Error("News render job could not acquire its worker lease.");
      const githubToken = String(env.GITHUB_ACTIONS_TOKEN || "");
      if (!githubToken) throw new Error("Cloudflare Worker secret GITHUB_ACTIONS_TOKEN is missing.");
      const repository = String(env.GITHUB_REPOSITORY || "pratikpha202-del/untraced-ai-clipper");
      const workflowRef = String(env.GITHUB_WORKFLOW_REF || "main");
      let sourceConfig = {};
      try { sourceConfig = JSON.parse(String(row.source_notes || "{}")); } catch {}
      const dispatchData = {
        project_id: row.project_id, user_id: String(userId), chat_id: String(chatId),
        topic: row.topic, language: row.language || "Marathi",
        duration_seconds: Number(row.duration_seconds || 40), script: String(row.script || ""),
        sources: Array.isArray(sourceConfig.sources) ? sourceConfig.sources : [],
        presenter_url: String(sourceConfig.presenter_url || "")
      };
      const raw = JSON.stringify(dispatchData);
      if (raw.length > 60000) throw new Error("News render payload exceeds GitHub Actions input limit.");
      const compressed = new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer());
      let binary = "";
      for (let offset = 0; offset < compressed.length; offset += 0x8000) binary += String.fromCharCode(...compressed.subarray(offset, offset + 0x8000));
      const payload = "gzip-base64:" + btoa(binary);
      if (payload.length > 65000) throw new Error("Compressed News payload exceeds GitHub Actions input limit.");
      const response = await fetch("https://api.github.com/repos/" + repository + "/actions/workflows/news-cpu-render.yml/dispatches", {
        method: "POST",
        headers: { "accept": "application/vnd.github+json", "authorization": "Bearer " + githubToken, "x-github-api-version": "2022-11-28", "content-type": "application/json", "user-agent": "UNTRACED-Cloudflare-Worker" },
        body: JSON.stringify({ ref: workflowRef, inputs: { project_id: row.project_id, user_id: String(userId), chat_id: String(chatId), payload } })
      });
      if (!response.ok) throw new Error("GitHub Actions dispatch failed (" + response.status + "): " + (await response.text()).slice(0, 300));
      await env.DB.prepare("UPDATE commentary_projects SET stage = 'news_render_queued', updated_at = ? WHERE project_id = ? AND status = 'render_queued'")
        .bind(new Date().toISOString(), row.project_id).run();
      await sendText(env, chatId, "🟡 NEWS CPU RENDER QUEUED\nTopic: " + row.topic + "\nProject: " + row.project_id + "\nIf footage or the approved 2D presenter is missing, the runner will report the exact blocker. Story renderer will not be used.");
    } catch (error) {
      const message = String(error?.message || error).slice(0, 500);
      await env.DB.prepare("UPDATE commentary_projects SET status = 'failed', progress_percent = 12, stage = 'news_render_dispatch_failed', last_error = ?, updated_at = ? WHERE project_id = ? AND status = 'render_queued'")
        .bind(message, new Date().toISOString(), row.project_id).run();
      if (newsJob?.job?.job_id) {
        await finishStudioJob(env.DB, newsJob.job.job_id, newsWorkerId, "failed", {
          errorCode: "news_render_dispatch_failed", error: message
        });
      }
      await sendText(env, chatId, "🔴 NEWS RENDER DISPATCH FAILED\n" + message);
    }
    return;
  }
  if (command === "/newsstatus") {
    const row = await env.DB.prepare(
      "SELECT project_id, mode, topic, status, progress_percent, stage, last_error, updated_at FROM commentary_projects WHERE user_id = ? ORDER BY updated_at DESC LIMIT 1"
    ).bind(userId).first();
    if (!row) {
      await sendText(env, chatId, "📰 NEWS STATUS\nNo News/Deep project found yet.");
      return;
    }
    const percent = Math.max(0, Math.min(100, Number(row.progress_percent || 0)));
    const state = row.status === "failed" ? "🔴 ERROR" :
      row.status === "rendered" ? "🟢 VIDEO READY" :
      row.status === "rendering" ? "🔵 RENDERING" :
      row.status === "render_queued" ? "🟡 QUEUED" :
      row.status === "approved" ? "🟠 APPROVED — RENDER NOT STARTED" :
      row.status === "awaiting_approval" ? "🟡 WAITING FOR SCRIPT APPROVAL" : String(row.status || "UNKNOWN").toUpperCase();
    await sendText(env, chatId, [
      "📰 UNTRACED " + String(row.mode || "NEWS").toUpperCase() + " STATUS", state,
      "Mode: " + String(row.mode || "news").toUpperCase(),
      "Topic: " + row.topic, "Project: " + row.project_id,
      "Progress: " + percent + "%", "Stage: " + String(row.stage || row.status),
      "Last update: " + String(row.updated_at || "unknown"),
      row.last_error ? "ERROR: " + String(row.last_error).slice(0, 700) : "Error: none recorded"
    ].join("\n"));
    return;
  }
  if (command === "/reelstatus") {
    const row = await env.DB.prepare(
      "SELECT project_id, status, source_file_id, drive_file_id, drive_file_name, error, created_at, updated_at FROM reel_projects WHERE user_id = ? ORDER BY updated_at DESC LIMIT 1"
    ).bind(String(userId)).first();
    const generatedRow = await env.DB.prepare(
      "SELECT project_id, topic, status, project_json, updated_at FROM projects WHERE user_id = ? AND json_extract(project_json, '$.content_mode') = 'reel_creator' ORDER BY updated_at DESC LIMIT 1"
    ).bind(String(userId)).first();
    if (generatedRow && (!row || String(generatedRow.updated_at || "") >= String(row.updated_at || ""))) {
      let generatedProject = {};
      try { generatedProject = JSON.parse(generatedRow.project_json || "{}"); } catch {}
      const generatedStatus = String(generatedProject.status || generatedRow.status || "unknown");
      const generatedDriveId = String(generatedProject.render?.variants?.["9:16"]?.drive_file_id || "");
      const generatedProgress = generatedStatus === "completed" ? 100
        : generatedStatus === "awaiting_video_approval" ? 95
        : generatedStatus === "script_awaiting_approval" ? 5
        : Math.max(0, Math.min(100, Number(generatedProject.telegram_status?.percent || 0)));
      await sendText(env, chatId, [
        "🎬 UNTRACED REEL CREATOR STATUS",
        "Mode: " + String(generatedProject.reel_creator?.mode || "topic").toUpperCase(),
        "Topic: " + String(generatedProject.topic || generatedRow.topic || ""),
        "Status: " + generatedStatus,
        "Stage: " + String(generatedProject.production?.status || generatedStatus),
        "Progress: " + generatedProgress + "%",
        "Project: " + String(generatedRow.project_id),
        "Private Drive: " + (generatedDriveId ? "SAVED — https://drive.google.com/file/d/" + generatedDriveId + "/view" : "Not saved yet"),
        generatedProject.render?.error ? "🔴 ERROR: " + String(generatedProject.render.error).slice(0, 700) : "Error: none recorded",
        "Updated: " + String(generatedRow.updated_at || "unknown")
      ].join("\n"));
      return;
    }
    if (!row) {
      await sendText(env, chatId, "🎬 REEL STATUS\\nNo Reel project found yet. Send an Instagram Reel link or upload a video.");
      return;
    }
    const status = String(row.status || "unknown").toLowerCase();
    const stages = {
      queued: { percent: 10, label: "🟡 QUEUED — runner is waiting to start" },
      rendering: { percent: 55, label: "🔵 PROCESSING — source download / 9:16 render" },
      awaiting_video_approval: { percent: 100, label: "🟢 PREVIEW READY — waiting for your approval" },
      video_approved: { percent: 100, label: "✅ VIDEO APPROVED — publishing has not started" },
      rejected: { percent: 100, label: "❌ REJECTED — project stopped" },
      cancel_requested: { percent: 0, label: "🟠 CANCELLATION REQUESTED" },
      cancelled: { percent: 0, label: "⚪ CANCELLED" },
      failed: { percent: 0, label: "🔴 FAILED — action required" }
    };
    const stage = stages[status] || { percent: 0, label: status.toUpperCase() };
    const lines = [
      "🎬 UNTRACED REELS STATUS",
      stage.label,
      "Project: " + String(row.project_id),
      "Progress: " + stage.percent + "% (stage estimate; not a frame-by-frame meter)",
      "Source: " + (String(row.source_file_id || "").startsWith("http") ? "Instagram URL" : "Telegram video"),
      "Private Drive: " + (row.drive_file_id ? "SAVED — " + String(row.drive_file_name || row.drive_file_id) : "Not saved yet"),
      "Last update: " + String(row.updated_at || "unknown"),
      status === "awaiting_video_approval" ? "Next: review the Telegram preview; do not approve until checked." : "",
      row.error ? "🔴 ERROR: " + String(row.error).slice(0, 900) : "Error: none recorded"
    ].filter(Boolean);
    await sendText(env, chatId, lines.join("\\n"));
    return;
  }
  if (command === "/studio" || command === "/projects") {
    const rows = await env.DB.prepare(
      "SELECT project_id, studio_type, status, stage, progress_percent, current_job_id, last_error, updated_at FROM studio_projects WHERE owner_user_id = ? ORDER BY updated_at DESC LIMIT 10"
    ).bind(String(userId)).all();
    const projects = rows.results || [];
    if (!projects.length) {
      await sendText(env, chatId, "UNTRACED STUDIO DASHBOARD\nNo projects are registered yet. Send /start to begin.");
      return;
    }
    const lines = projects.map((row, index) =>
      (index + 1) + ". " + String(row.studio_type || "studio").toUpperCase() + " — " + String(row.status || "unknown") +
      "\nStage: " + String(row.stage || "—") + " | " + Math.max(0, Math.min(100, Number(row.progress_percent || 0))) + "%" +
      "\nID: " + String(row.project_id) +
      (row.current_job_id ? "\nJob: " + String(row.current_job_id) : "") +
      (row.last_error ? "\nError: " + String(row.last_error).slice(0, 180) : "") +
      "\nUpdated: " + String(row.updated_at || "—")
    );
    await sendText(env, chatId, "UNTRACED STUDIO DASHBOARD\n\n" + lines.join("\n\n"));
    return;
  }
  if (command === "/queue") {
    const rows = await env.DB.prepare(
      "SELECT job_id, project_id, studio_type, stage, status, attempt_count, max_attempts, lease_expires_at, error_message FROM studio_jobs WHERE owner_user_id = ? AND status IN ('queued','running','cancel_requested') ORDER BY created_at ASC LIMIT 20"
    ).bind(String(userId)).all();
    const jobs = rows.results || [];
    if (!jobs.length) {
      await sendText(env, chatId, "UNTRACED JOB QUEUE\nNo queued or running jobs.");
      return;
    }
    const lines = jobs.map((job, index) =>
      (index + 1) + ". " + String(job.studio_type).toUpperCase() + " / " + String(job.stage) + " — " + String(job.status) +
      "\nProject: " + String(job.project_id) +
      "\nAttempts: " + Number(job.attempt_count || 0) + "/" + Number(job.max_attempts || 0) +
      (job.lease_expires_at ? "\nLease until: " + String(job.lease_expires_at) : "") +
      (job.error_message ? "\nError: " + String(job.error_message).slice(0, 180) : "")
    );
    await sendText(env, chatId, "UNTRACED JOB QUEUE\n\n" + lines.join("\n\n"));
    return;
  }
  if (command === "/status") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project) {
      await sendText(env, chatId, "UNTRACED STATUS\nNo project found yet. Send /start to create one.");
      return;
    }
    const saved = project.telegram_status || {};
    const production = project.production || {};
    const render = project.render || {};
    const imageRecovery = project.supervisor?.image_recovery || {};
    const workflowLock = await env.DB.prepare(
      "SELECT owner_id, active_stage, lease_expires_at FROM production_workflow_locks WHERE project_id = ?"
    ).bind(project.project_id).first();
    const scenes = Array.isArray(production.scenes) ? production.scenes : [];
    const progress = calculateProductionProgress(project);
    const error = project.last_production_error || production.last_error ||
      (render.status === "failed" ? { stage: "Video render", message: render.error || "Render failed" } : null);
    const waitingForAutoRetry = Boolean(error && production.status === "waiting_for_provider" &&
      production.scene_status === "generating");
    const lastUpdateMs = Date.parse(String(saved.updated_at || ""));
    const statusAgeMs = Number.isFinite(lastUpdateMs) ? Date.now() - lastUpdateMs : null;
    const staleStatus = statusAgeMs !== null && statusAgeMs > 10 * 60 * 1000 &&
      !waitingForAutoRetry && !error && render.status !== "delivered_for_approval";
    const recordedWork = String(saved.current_work || "").trim();
    const currentWork = waitingForAutoRetry
      ? "🟡 WAITING FOR FREE AI PROVIDER — automatic retry is queued. Saved scene checkpoints are preserved; no need to press /produce. Last issue: " + String(error.message || "Provider cooldown")
      : error ? String(error.stage || "Production") + ": " + String(error.message || "Needs attention")
      : staleStatus
        ? "⚠️ NO LIVE PROGRESS UPDATE for " + Math.floor(statusAgeMs / 60000) + " minutes. Last recorded task: " + (recordedWork || "Not recorded") + ". This is a stale heartbeat, not proof that the Editor Agent is still running."
        : recordedWork || "Waiting for the next production task.";
    const state = waitingForAutoRetry ? "🟡 WAITING — AUTO RETRY"
      : error ? "🔴 NEEDS ATTENTION"
      : render.status === "delivered_for_approval" ? "🟢 VIDEO READY FOR APPROVAL"
      : staleStatus ? "🟠 STALE STATUS — CHECK REQUIRED"
      : String(saved.state || "🔵 WORKING");
    const lines = [
      "🎬 UNTRACED AI STUDIO",
      state,
      "Project: " + String(project.topic || project.project_id || "Production"),
      ...buildStatusIdentityLines(project),
      "Project stage: " + String(project.status || "unknown"),
      "OVERALL PROGRESS: " + progress.percent + "%",
      ...progress.lines,
      "Scene prompts saved: " + scenes.filter((scene) => scene?.image_prompt).length + (production.target_scene_count ? "/" + production.target_scene_count : ""),
      "Render: " + String(render.status || "not queued"),
      "Final video: " + (render.status === "delivered_for_approval" && render.telegram_video_file_id
        ? "Telegram preview delivered"
        : "Not yet verified as delivered"),
      "Image engine state: " + String(project.images?.status || "not recorded"),
      "Supervisor decision: " + String(imageRecovery.decision || "not yet recorded"),
      "Supervisor reason: " + String(imageRecovery.reason || "not yet recorded"),
      "Last recovery check: " + String(imageRecovery.checked_at || "not recorded"),
      "Recovery queue: " + String(imageRecovery.queue_status || "not attempted"),
      "Recovery error: " + String(imageRecovery.error || "none").slice(0, 220),
      "Workflow lock: " + (workflowLock
        ? String(workflowLock.owner_id || "owner missing") + " | " + String(workflowLock.active_stage || "stage unknown") + " | expires " + String(workflowLock.lease_expires_at || "unknown")
        : "none"),
      "",
      "CURRENT WORK",
      currentWork
    ];
    // Surface the persisted character QC evidence in /status so a manual-review
    // stop is actionable; never trigger generation or alter saved assets here.
    const characterGeneration = production.character_asset_generation || {};
    const characterQc = characterGeneration.visual_qc_report ||
      production.character_assets?.[characterGeneration.character_id]?.visual_qc_report || null;
    if (characterGeneration.status === "manual_review" || characterQc) {
      const qcChecks = characterQc?.checks && typeof characterQc.checks === "object"
        ? Object.entries(characterQc.checks)
          .filter(([, value]) => normalizeCharacterQcCheck(value) !== "pass")
          .slice(0, 8).map(([name, value]) => name + ": " + normalizeCharacterQcCheck(value)) : [];
      const qcDefects = Array.isArray(characterQc?.defects)
        ? characterQc.defects.slice(0, 6).map((item) => String(item).slice(0, 180)) : [];
      const qcCorrections = Array.isArray(characterQc?.correction_instructions)
        ? characterQc.correction_instructions.slice(0, 6).map((item) =>
          typeof item === "object" ? String(item.part || "unknown part") + ": " + String(item.instruction || "").slice(0, 160) : String(item).slice(0, 180)) : [];
      lines.push(
        "",
        "CHARACTER VISUAL QC DIAGNOSTIC",
        "Character: " + String(characterGeneration.character_id || characterQc?.character_id || "not reported"),
        "QC status: " + String(characterQc?.status || characterGeneration.status || "report unavailable"),
        "Confidence: " + (Number.isFinite(Number(characterQc?.confidence)) ? String(characterQc.confidence) : "not supplied"),
        "Failed checks: " + (qcChecks.length ? qcChecks.join(" | ") : "not identified in saved report"),
        "Observed defects: " + (qcDefects.length ? qcDefects.join(" | ") : "none supplied"),
        "Targeted corrections: " + (qcCorrections.length ? qcCorrections.join(" | ") : "none supplied; do not regenerate blindly"),
        "QC model: " + String(characterQc?.model || "not recorded"),
        "QC response: " + String(characterQc?.raw_answer || "not retained").slice(0, 900)
      );
    }
    if (saved.updated_at) lines.push("", "Last progress update: " + saved.updated_at);
    const statusBody = lines.join("\n").slice(0, 3500);
    // Register /status as the persistent live-status message. Production stage
    // updates use updateProductionProgress(), which edits this same message.
    // The webhook acknowledgement is the visible reply for this command. Convert it
    // in place into the persistent status message so the user never sees it disappear.
    let statusMessageId = Number(update.__status_ack_message_id || saved.message_id || 0);
    if (statusMessageId && (update.__status_ack_message_id || Number(saved.chat_id || chatId) === Number(chatId))) {
      try {
        await telegram(env, "editMessageText", {
          chat_id: chatId, message_id: statusMessageId, text: statusBody,
          reply_markup: { inline_keyboard: [] }
        });
      } catch (editError) {
        if (/message is not modified/i.test(String(editError?.message || editError))) {
          // Existing message already contains the latest snapshot.
        } else {
          console.warn("Could not refresh persistent status message; creating a replacement", editError);
          statusMessageId = 0;
        }
      }
    } else {
      statusMessageId = 0;
    }
    if (!statusMessageId) {
      const sent = await telegram(env, "sendMessage", { chat_id: chatId, text: statusBody });
      statusMessageId = Number(sent?.message_id || 0);
    }
    if (statusMessageId) {
      project.telegram_status = {
        ...saved,
        chat_id: Number(chatId),
        message_id: statusMessageId
      };
      // Do not touch projects.updated_at: that timestamp drives stale-job recovery.
      await env.DB.prepare("UPDATE projects SET project_json = ? WHERE project_id = ?")
        .bind(JSON.stringify(project), project.project_id).run();
    }
    return;
  }
  if (["/health", "/errors", "/doctor", "/diagnose"].includes(command)) {
    if (!admin) {
      await sendText(env, chatId, "Admin access required for technical diagnostics.");
      return;
    }
    let dbOk = false;
    let dbError = "";
    try {
      if (!env.DB) throw new Error("D1 binding DB is missing");
      await env.DB.prepare("SELECT 1 AS ok").first();
      dbOk = true;
    } catch (error) {
      dbError = String(error?.message || error).slice(0, 240);
    }
    let project = null;
    try {
      const projectId = dbOk ? await getLatestProject(env, userId) : null;
      project = projectId ? await getProject(env, projectId) : null;
    } catch (error) {
      dbError = dbError || String(error?.message || error).slice(0, 240);
    }
    if (command === "/errors") {
      const errors = collectProjectErrors(project);
      const output = [
        "🧾 UNTRACED SAVED ERRORS",
        "Project: " + String(project?.topic || project?.project_id || "No project found"),
        ...(errors.length ? errors.map((item, index) => (index + 1) + ". [" + item.stage + "] " + item.message) : ["No saved production errors found."]),
        "",
        "This command shows saved project errors; Cloudflare live runtime logs are not exposed by the Bot."
      ].join("\n");
      await sendText(env, chatId, output);
      return;
    }
    let studioSummary = null;
    if (dbOk && (command === "/doctor" || command === "/diagnose")) {
      studioSummary = { registry: [], queueCount: 0, commentaryCount: 0, reelCount: 0, lookupErrors: [] };
      const read = async (label, sql) => {
        try { return await env.DB.prepare(sql).bind(userId).all(); }
        catch (error) {
          studioSummary.lookupErrors.push(label + " lookup failed: " + String(error?.message || error).slice(0, 140));
          return { results: [] };
        }
      };
      const [registry, queue, commentary, reels] = await Promise.all([
        read("Studio registry", "SELECT studio_type, status, COUNT(*) AS count FROM studio_projects WHERE owner_user_id = ? GROUP BY studio_type, status ORDER BY studio_type, status"),
        read("Job queue", "SELECT COUNT(*) AS count FROM studio_jobs WHERE owner_user_id = ? AND status IN ('queued','running','cancel_requested')"),
        read("News/Deep", "SELECT COUNT(*) AS count FROM commentary_projects WHERE user_id = ?"),
        read("Reels", "SELECT COUNT(*) AS count FROM reel_projects WHERE user_id = ?")
      ]);
      studioSummary.registry = registry.results || [];
      studioSummary.queueCount = Number(queue.results?.[0]?.count || 0);
      studioSummary.commentaryCount = Number(commentary.results?.[0]?.count || 0);
      studioSummary.reelCount = Number(reels.results?.[0]?.count || 0);
    }
    await sendText(env, chatId, buildDiagnostics({
      project,
      dbOk,
      dbError,
      env,
      now: Date.now(),
      detailed: command === "/doctor" || command === "/diagnose",
      studioSummary
    }));
    return;
  }
  if (command === "/connectall") {
    try {
      const [youtubeUrl, driveUrl, metaUrl] = await Promise.all([
        createYoutubePublishAuthorizationUrl(env, userId),
        createGoogleDriveAuthorizationUrl(env, userId),
        createMetaAuthorizationUrl(env, userId)
      ]);
      await sendText(env, chatId,
        "🔐 UNTRACED — CONNECT ALL ACCOUNTS\nComplete each permission screen below using the same Google/Meta accounts you want UNTRACED to publish to.\n\n1) YouTube upload permission\n2) Private Google Drive file permission\n3) Facebook Page + linked Instagram Professional permissions\n\nTokens are encrypted before storage. Connecting does not upload or publish anything. After all three, send /connections.",
        { inline_keyboard: [
          [{ text: "1. Connect YouTube", url: youtubeUrl }],
          [{ text: "2. Connect Private Drive", url: driveUrl }],
          [{ text: "3. Connect Facebook + Instagram", url: metaUrl }]
        ] });
    } catch (error) {
      await sendText(env, chatId, "Connect-all setup is not ready: " + String(error?.message || error).slice(0, 350));
    }
    return;
  }
  if (command === "/connectyoutube") {
    try {
      const authorizationUrl = await createYoutubePublishAuthorizationUrl(env, userId);
      await sendText(env, chatId, "Connect the YouTube channel that should receive UNTRACED videos. Google will request YouTube upload permission only. Private Drive is connected separately with /connectdrive. Nothing publishes during connection.", { inline_keyboard: [[{ text: "Connect YouTube", url: authorizationUrl }]] });
    } catch (error) {
      await sendText(env, chatId, "YouTube connection is not ready: " + String(error?.message || error).slice(0, 300));
    }
    return;
  }
  if (command === "/connectflow") {
    await sendText(env, chatId,
      "🌐 GOOGLE FLOW\nOpen Google Flow in your browser and sign in with your Google account.\n\nImportant: this opens Flow on your phone; signing in here does not transfer the browser session to UNTRACED's cloud worker. Automatic Flow image generation will remain inactive until a supported persistent browser connection is configured.",
      { inline_keyboard: [[{ text: "Open Google Flow", url: "https://labs.google/fx/tools/flow" }]] });
    return;
  }
  if (command === "/connectdrive") {
    try {
      const authorizationUrl = await createGoogleDriveAuthorizationUrl(env, userId);
      await sendText(env, chatId, "Connect the private Google Drive account where UNTRACED will store temporary MP4s. Google will request Drive file permission only. Nothing is uploaded or published during connection.", { inline_keyboard: [[{ text: "Connect Private Drive", url: authorizationUrl }]] });
    } catch (error) {
      await sendText(env, chatId, "Private Drive connection is not ready: " + String(error?.message || error).slice(0, 300));
    }
    return;
  }
  if (command === "/connections") {
    const yt = await env.DB.prepare("SELECT user_id FROM youtube_publish_tokens WHERE user_id = ?").bind(userId).first();
    const drive = await env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?").bind(userId).first();
    const meta = await env.DB.prepare("SELECT page_name, instagram_username FROM meta_social_tokens WHERE user_id = ?").bind(userId).first();
    const allConnected = Boolean(yt && drive && meta);
    await sendText(env, chatId, (allConnected ? "✅ UNTRACED — ALL CONNECTIONS SUCCESSFUL" : "UNTRACED CONNECTION STATUS") +
      "\nYouTube: " + (yt ? "Connected" : "Not connected — /connectyoutube") +
      "\nPrivate Google Drive: " + (drive ? "Connected" : "Not connected — /connectdrive") +
      "\nFacebook Page: " + (meta ? (meta.page_name || "Connected") : "Not connected — /connectall") +
      "\nInstagram: " + (meta ? ("@" + (meta.instagram_username || "Professional account")) : "Not connected — /connectall") +
      "\nGoogle Flow: Browser shortcut available — /connectflow (login in your phone browser does not yet connect the cloud worker)." +
      (allConnected ? "\n\nYouTube, Drive and Meta connections are ready. Credentials are encrypted. Nothing has been published." : ""),
      { inline_keyboard: [[{ text: "Open Google Flow", url: "https://labs.google/fx/tools/flow" }]] });
    return;
  }
  if (command === "/publish") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project || project.status !== "metadata_approved" || project.metadata?.status !== "approved" ||
        !allMetadataApproved(project.metadata?.platforms, project)) {
      await sendText(env, chatId, "Publishing is not ready. Approve the required video output and its selected platform metadata first.");
      return;
    }
    const token = await env.DB.prepare("SELECT user_id FROM youtube_publish_tokens WHERE user_id = ?").bind(userId).first();
    const driveToken = await env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?").bind(userId).first();
    if (!token || !driveToken) {
      await sendText(env, chatId, "Both connections are required. Check /connections, then use /connectyoutube and /connectdrive for any missing account.");
      return;
    }
    const targets = platformMetadataForProject(project)
      .filter((item) => ["youtube_shorts", "youtube_long"].includes(item.key));
    const missing = targets.filter((item) => !project.render?.variants?.[item.video]?.drive_file_id);
    if (!targets.length || missing.length) {
      await sendText(env, chatId, "Private Google Drive copy is missing for: " + (missing.map((item) => item.label).join(", ") || "selected YouTube output") + ". Check the render before publishing.");
      return;
    }
    const refRow = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
    if (!refRow?.ref) { await sendText(env, chatId, "Project approval reference is missing. Publishing is paused."); return; }
    const reviewLines = targets.map((item) => item.label + ": " + project.metadata.platforms[item.key].title + " (" + project.metadata.platforms[item.key].visibility + ")");
    await sendText(env, chatId, "FINAL PUBLISH REVIEW\n" + reviewLines.join("\n") + "\n\nTap APPROVE PUBLISH to upload only these approved YouTube destinations. This action cannot be automatically undone.", {
      inline_keyboard: [[{ text: "APPROVE PUBLISH", callback_data: "publish_confirm:" + refRow.ref }]]
    });
    return;
  }
  if (command === "/repairrender") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project || project.status !== "metadata_approved" || project.metadata?.status !== "approved" || !allMetadataApproved(project.metadata?.platforms, project)) {
      await sendText(env, chatId, "Drive repair requires the approved project and all selected metadata reviews. Current status: " + (project?.status || "no project") + ". Nothing was changed.");
      return;
    }
    const [youtubeConnection, driveConnection] = await Promise.all([
      env.DB.prepare("SELECT user_id FROM youtube_publish_tokens WHERE user_id = ?").bind(userId).first(),
      env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?").bind(userId).first()
    ]);
    if (!youtubeConnection || !driveConnection) {
      await sendText(env, chatId, "Connect YouTube and Private Google Drive before repairing approved video copies. Nothing was rendered or published.");
      return;
    }
    const scenes = project.production?.scenes || [];
    const missingSceneFiles = scenes.filter((scene) => !scene.image_file_id).length;
    if (!project.voice?.file_id || !scenes.length || missingSceneFiles) {
      await sendText(env, chatId, "Drive repair paused: narration or scene source files are missing (" + (scenes.length - missingSceneFiles) + "/" + scenes.length + " scene files). Existing project data is preserved.");
      return;
    }
    project.render = {
      ...(project.render || {}),
      status: "repair_queued",
      repair_only: true,
      repair_requested_at: new Date().toISOString(),
      repair_previous_status: project.status
    };
    await saveProject(env, project);
    await sendText(env, chatId, "🔧 UNTRACED PRIVATE DRIVE REPAIR QUEUED\nYour approved script, narration, scene images, video approval and metadata are preserved. The renderer will recreate only the required output format(s): " + requiredRenderAspects(project).join(", ") + ". Files will be saved privately to Drive. It will not send a new preview or publish anything. The queue checks every 5 minutes.");
    return;
  }
  if (command === "/render") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project || project.status !== "images_ready") {
      await sendText(env, chatId, "No project is waiting for rendering. Current status: " + (project?.status || "no project"));
      return;
    }
    const refRow = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
    if (!refRow?.ref) { await sendText(env, chatId, "Project reference is missing; rendering cannot resume."); return; }
    const syntheticUpdate = { callback_query: { from: { id: Number(userId) }, message: { chat: { id: chatId } }, data: "approve:" + refRow.ref } };
    await dispatchApprovedRender(env, syntheticUpdate);
    return;
  }
  if (command === "/metadata") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project || !["video_approved", "awaiting_metadata_approval"].includes(project.status)) { await sendText(env, chatId, "Approve the required video output(s) first. Current status: " + (project?.status || "no project")); return; }
    await startPublishingMetadataReview(env, chatId, project);
    return;
  }
  if (await handleMetadataEditText(env, chatId, userId, text)) return;
  if (command === "/start") { await beginWizard(env, chatId, userId); return; }
  if (command === "/cancelproject") {
    const requestedId = String(text || "").trim().split(/\s+/)[1] || "";
    if (!requestedId) {
      const latest = await env.DB.prepare(
        "SELECT project_id, studio_type, status FROM studio_projects WHERE owner_user_id = ? AND status NOT IN ('completed','video_approved','metadata_approved','published','cancelled','rejected','failed','cleanup_cancelled') ORDER BY updated_at DESC LIMIT 1"
      ).bind(String(userId)).first();
      await sendText(env, chatId, latest
        ? "To cancel one project, send:\n/cancelproject " + String(latest.project_id) + "\n\nLatest active: " + String(latest.studio_type).toUpperCase() + " — " + String(latest.status)
        : "No active Studio project was found.");
      return;
    }
    const registry = await env.DB.prepare(
      "SELECT project_id, studio_type, source_table, status FROM studio_projects WHERE project_id = ? AND owner_user_id = ?"
    ).bind(requestedId, String(userId)).first();
    if (!registry) {
      await sendText(env, chatId, "Project not found in your Studio dashboard. Check /studio for the exact project ID.");
      return;
    }
    const now = new Date().toISOString();
    if (registry.source_table === "projects") {
      const project = await getProject(env, requestedId);
      if (!project) { await sendText(env, chatId, "Project record is missing; no assets were deleted."); return; }
      if (["completed","video_approved","metadata_approved","published","cancelled","cleanup_cancelled"].includes(String(project.status))) {
        await sendText(env, chatId, "This project is already complete or cancelled: " + String(project.status));
        return;
      }
      await requestProjectJobsCancellation(env.DB, requestedId, String(userId));
      project.status = "cancelled";
      project.cancelled_at = now;
      project.cancelled_by = String(userId);
      project.cancellation_reason = "user_cancelproject_command";
      if (project.production) project.production.status = "cancelled";
      if (project.render) project.render.status = "cancelled";
      await saveProject(env, project);
      await env.DB.prepare("DELETE FROM production_workflow_locks WHERE project_id = ?").bind(requestedId).run();
      await finishCurrentStudioProjectJob(env.DB, requestedId, String(userId), "cancelled", { errorCode: "project_cancelled" });
      await releaseStudioProjectLock(env.DB, requestedId);
      await sendText(env, chatId, "🛑 Project cancelled: " + requestedId + "\nExisting Drive assets were preserved. No new production output will be accepted.");
      return;
    }
    if (registry.source_table === "commentary_projects") {
      const row = await env.DB.prepare("SELECT status FROM commentary_projects WHERE project_id = ? AND user_id = ?")
        .bind(requestedId, String(userId)).first();
      if (!row) { await sendText(env, chatId, "News/Deep project record not found."); return; }
      await requestProjectJobsCancellation(env.DB, requestedId, String(userId));
      const running = ["render_queued","rendering","cancel_requested"].includes(String(row.status));
      await env.DB.prepare("UPDATE commentary_projects SET status = ?, stage = ?, updated_at = ? WHERE project_id = ? AND user_id = ?")
        .bind(running ? "cancel_requested" : "cancelled", running ? "cancel_requested" : "cancelled_by_user", now, requestedId, String(userId)).run();
      if (!running) {
        await finishCurrentStudioProjectJob(env.DB, requestedId, String(userId), "cancelled", { errorCode: "project_cancelled" });
        await releaseStudioProjectLock(env.DB, requestedId);
      }
      await sendText(env, chatId, running
        ? "🟠 Cancellation requested for " + String(registry.studio_type).toUpperCase() + " project " + requestedId + ". The runner will stop at its next checkpoint."
        : "🛑 " + String(registry.studio_type).toUpperCase() + " project cancelled: " + requestedId);
      return;
    }
    if (registry.source_table === "reel_projects") {
      const row = await env.DB.prepare("SELECT status FROM reel_projects WHERE project_id = ? AND user_id = ?")
        .bind(requestedId, String(userId)).first();
      if (!row) { await sendText(env, chatId, "Source-video Reel project record not found."); return; }
      await requestProjectJobsCancellation(env.DB, requestedId, String(userId));
      const running = ["rendering","cancel_requested"].includes(String(row.status));
      await env.DB.prepare("UPDATE reel_projects SET status = ?, error = ?, updated_at = ? WHERE project_id = ? AND user_id = ?")
        .bind(running ? "cancel_requested" : "cancelled", running ? "Cancellation requested by user." : "", now, requestedId, String(userId)).run();
      if (!running) {
        await finishCurrentStudioProjectJob(env.DB, requestedId, String(userId), "cancelled", { errorCode: "project_cancelled" });
        await releaseStudioProjectLock(env.DB, requestedId);
      }
      await sendText(env, chatId, running
        ? "🟠 Reel cancellation requested: " + requestedId + ". The runner will stop at its next checkpoint."
        : "🛑 Reel project cancelled: " + requestedId);
      return;
    }
    await sendText(env, chatId, "This project source is not supported by /cancelproject yet. No files were deleted.");
    return;
  }
  if (command === "/cancel") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project || String(project.owner_user_id || "") !== String(userId) ||
        ["video_approved", "awaiting_metadata_approval", "metadata_approved", "published", "completed", "cancelled", "cleanup_cancelled"].includes(project.status)) {
      if (await cancelLatestNewsProject(env, chatId, userId)) return;
      const reel = await env.DB.prepare(
        "SELECT project_id, status FROM reel_projects WHERE user_id = ? AND status IN ('rendering','awaiting_video_approval','cancel_requested') ORDER BY updated_at DESC LIMIT 1"
      ).bind(userId).first();
      if (reel) {
        const cancelAt = new Date().toISOString();
        await requestProjectJobsCancellation(env.DB, reel.project_id, String(userId));
        if (reel.status === "rendering") {
          await env.DB.prepare("UPDATE reel_projects SET status = 'cancel_requested', updated_at = ? WHERE project_id = ? AND status = 'rendering'")
            .bind(cancelAt, reel.project_id).run();
          await sendText(env, chatId, "🛑 Reel cancellation requested. Active CPU runner must stop at its Drive checkpoint before the global Studio lock is released. Existing Drive assets are preserved.");
        } else {
          await env.DB.prepare("UPDATE reel_projects SET status = 'cancelled', updated_at = ? WHERE project_id = ? AND status = 'awaiting_video_approval'")
            .bind(cancelAt, reel.project_id).run();
          await releaseStudioProjectLock(env.DB, reel.project_id);
          await sendText(env, chatId, "🛑 Reel project cancelled. Existing private Drive video is preserved; no publishing occurred.");
        }
        return;
      }
      if (!project) {
        if (command === "/cancel") { await cancelWizard(env, chatId, userId); return; }
        await sendText(env, chatId, "Tumcha active project sapadla nahi. /status check kara.");
        return;
      }
      if (String(project.owner_user_id || "") !== String(userId)) {
        await sendText(env, chatId, "Tumcha active project sapadla nahi. /status check kara.");
        return;
      }
      await sendText(env, chatId, "Ha project already complete kiwa cancelled aahe. Status: " + project.status);
      return;
    }
    project.status = "cancelled";
    project.cancelled_at = new Date().toISOString();
    project.cancelled_by = String(userId);
    project.cancellation_reason = "user_requested";
    if (project.series?.enabled) project.series.status = "cancelled";
    if (project.production) project.production.status = "cancelled";
    await requestProjectJobsCancellation(env.DB, project.project_id, String(userId));
    await env.DB.prepare("UPDATE projects SET status = ?, project_json = ?, updated_at = ? WHERE project_id = ? AND user_id = ? AND status NOT IN ('video_approved','awaiting_metadata_approval','metadata_approved','published','completed','cleanup_cancelled')")
      .bind("cancelled", JSON.stringify(project), project.cancelled_at, project.project_id, String(userId)).run();
    await env.DB.prepare("DELETE FROM production_workflow_locks WHERE project_id = ?").bind(project.project_id).run();
    await releaseStudioProjectLock(env.DB, project.project_id);
    await sendText(env, chatId, "🛑 Project cancel kela. Pudhil production thambel. Existing script, audio, video ani Drive checkpoints delete kele nahit. Ata navin story pathavu shakto.");
    return;
  }
  if (command === "/back") { await backWizard(env, chatId, userId); return; }
  if (command === "/help") {
    await sendText(env, chatId, "UNTRACED CREATOR BOT\nBot replies use plain text and buttons only; no charts or tables.\n/start - guided content setup\n/demo - render and send the 2D demo MP4 here\n/cancel - cancel setup or latest Story\n/cancelproject PROJECT_ID - cancel one project across Studios\n/back - change topic\n/story topic | English | 8 - YouTube long-form story\n/news topic | optional source notes - choose language + 40/60/90 sec\n/deep topic | optional source notes - choose language + 2/3/4 min\n/reels - Topic to Reel, Script to Reel, or Source Video to Reel\n/approve - approve latest pending commentary script\n/newsstatus - News/Deep progress and error status\n/status - selected Story project progress\n/studio or /projects - all studios in one dashboard\n/queue - queued/running jobs across studios\n/trends - India Top 5 trend scan + five sourced script drafts (admin)\n/report - story completion ETA and daily provider/resource report\n/health - Bot, D1 and provider configuration health (admin)\n/doctor - detailed project and checkpoint diagnosis (admin)\n/errors - saved production errors (admin)\n/prompts - saved scene prompts\n/clean or /clear - Admin safe cleanup with confirmation\n/metadata - retry metadata generation after video approval\nScript approval automatically starts scenes, narration and the Flow manifest.\n/usage - admin report\n\nStory Studio creates YouTube Long videos only. Reels Studio creates short-form vertical videos through Topic, Script or Source Video modes. Publishing requires a separate approval. UNTRACED branding and platform CTA rules are included in the plan.");
    return;
  }
  if (command === "/useproject" || command === "/selectproject") {
    const requestedId = text.split(/\s+/)[1] || "";
    if (!requestedId) {
      await sendText(env, chatId, "Usage: /useproject PROJECT_ID\nSelect the original approved project using its full project ID.");
      return;
    }
    const row = await env.DB.prepare("SELECT user_id FROM projects WHERE project_id = ?").bind(requestedId).first();
    const project = await getProject(env, requestedId);
    if (!project || !row || String(row.user_id) !== userId || String(project.owner_user_id || "") !== userId) {
      await sendText(env, chatId, "Project not found or it does not belong to your Telegram account. Nothing was changed.");
      return;
    }
    if (!canSelectProjectForProduction(project)) {
      await sendText(env, chatId, "This project does not have an approved script, so it cannot be selected for production. Current status: " + project.status);
      return;
    }
    await setLatestProject(env, userId, requestedId);
    await sendText(env, chatId, "Selected your saved approved project.\nTopic: " + project.topic + "\nStatus: " + project.status + "\nProject: " + project.project_id + "\n\nIf script approval is already complete, automatic production will resume in the background.");
    return;
  }
  if (command === "/recoverdialogue") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project || String(project.owner_user_id || "") !== String(userId) ||
        project.script?.status !== "approved" ||
        !["voice_generating", "voice_failed", "voice_ready", "images_generating", "images_ready"].includes(project.status)) {
      await sendText(env, chatId, "Dialogue recovery थांबवले: approved script असलेला resumable project सापडला नाही. Existing files बदललेले नाहीत.");
      return;
    }
    const scenes = Array.isArray(project.production?.scenes) ? project.production.scenes : [];
    const target = Number(project.production?.target_scene_count || 0);
    const completePrompts = Number.isInteger(target) && target > 0 && scenes.length >= target &&
      Array.from({ length: target }, (_, index) => scenes.find((scene) => Number(scene.scene) === index + 1)?.image_prompt).every(Boolean);
    if (!completePrompts || !project.production?.character_bible?.characters?.length) {
      await sendText(env, chatId, "Dialogue recovery थांबवले: complete numbered scene prompts किंवा Character Bible checkpoint missing आहे. कोणतेही saved assets बदललेले नाहीत.");
      return;
    }
    if (project.voice?.character_dialogue?.status === "preview_ready" && project.voice.character_dialogue.file_id) {
      await sendText(env, chatId, "Scene-specific dialogue आधीच तयार आहे. Duplicate audio generation टाळली; /status तपास.");
      return;
    }
    const refRow = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
    if (!refRow?.ref) {
      await sendText(env, chatId, "Dialogue recovery queue झाला नाही: approved project reference missing आहे. Existing checkpoints सुरक्षित आहेत.");
      return;
    }
    const workflowId = createProductionResumeWorkflowId("dialogue", project.project_id, crypto.randomUUID());
    const continuation = {
      callback_query: { from: { id: Number(userId) }, message: { chat: { id: chatId } }, data: "approve:" + refRow.ref },
      auto_approved_project: true,
      auto_dialogue_resume: true
    };
    try {
      await env.TELEGRAM_WORKFLOW.create({ id: workflowId, params: { update: continuation } });
      await sendText(env, chatId,
        "🔵 Targeted Dialogue recovery queue झाला. Approved script, narration आणि saved scene prompts reuse होतील; existing scene images overwrite/regenerate होणार नाहीत. Gemini TTS ऐवजी free Mithi CPU voice engine वापरला जाईल. Dialogue WAV private Drive मध्ये save झाल्यावर Flow → उरलेल्या images → preview-first QC policy → render पुढे जाईल. /status तपास.");
    } catch (error) {
      await sendText(env, chatId, "Dialogue recovery queue failed: " + String(error?.message || error).slice(0, 250) + ". Existing checkpoints सुरक्षित आहेत.");
    }
    return;
  }
  if (command === "/produce") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project) { await sendText(env, chatId, "No saved project found. Send /story first."); return; }
    if (project.script?.status !== "approved") {
      await sendText(env, chatId, "Production requires an approved script. Current status: " + project.status);
      return;
    }
    // Resume an interrupted Scene Agent through a fresh Durable Workflow.
    // Each missing scene has its own durable checkpoint; approved upstream assets are reused.
    if (["scene_generating", "production_pack_failed"].includes(project.status) &&
        project.production?.character_bible?.characters?.length &&
        project.voice?.status === "ready" && Number(project.voice?.duration_seconds) > 0) {
      const statusRef = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
      if (!statusRef?.ref) {
        await sendText(env, chatId, "Scene recovery cannot start because the project approval reference is missing. Existing assets are preserved for manual review.");
        return;
      }
      const scenes = project.production?.scenes || [];
      const target = Number(project.production?.target_scene_count || estimateSceneCount(project.files?.["scripts/narration.txt"], 7, 135, project.voice.duration_seconds));
      const nextScene = selectNextScenePromptBatch(scenes, target, 1);
      if (!nextScene) {
        await sendText(env, chatId, "All numbered scene prompts are already saved. Use /status; the next stage can be resumed separately.");
        return;
      }
      const continuation = {
        callback_query: { from: { id: Number(userId) }, message: { chat: { id: chatId } }, data: "approve:" + statusRef.ref },
        auto_approved_project: true,
        auto_scene_resume: true
      };
      const checkpoint = Date.parse(String(project.updated_at || ""));
      if (!Number.isFinite(checkpoint)) {
        await sendText(env, chatId, "Scene recovery paused: project checkpoint timestamp is invalid. Existing assets are preserved for manual review.");
        return;
      }
      const workflowId = createProductionResumeWorkflowId("scene", project.project_id, crypto.randomUUID());
      try {
        await env.TELEGRAM_WORKFLOW.create({ id: workflowId, params: { update: continuation } });
        await sendText(env, chatId, "🔵 Scene Agent recovery queued. Resuming from missing scene " + nextScene.start + "/" + target + ". Saved prompts, approved script and narration will be reused; one scene per durable checkpoint. Use /status to track progress.");
      } catch (error) {
        if (/already exists|duplicate|conflict/i.test(String(error?.message || error))) {
          await sendText(env, chatId, "🔵 Scene Agent recovery is already queued for this checkpoint. No duplicate job was started; use /status.");
        } else throw error;
      }
      return;
    }
    // /produce must resume image generation when the approved project is already
    // past the production-pack stage. Re-creating the character/scene pack here
    // would reset the project and bypass the resumable Image Agent workflow.
    if (["images_generating", "images_ready", "video_rejected"].includes(project.status)) {
      if (project.status === "video_rejected" && project.render?.feedback_request?.status === "awaiting_text") {
        await sendText(env, chatId, "Your video revision feedback is still pending. Send the requested correction details first; QC recovery will not interrupt that review.");
        return;
      }
      const scenes = project.production?.scenes || [];
      const nextImage = selectNextImageBatch(scenes, 1)[0];
      // Resume from the next missing or structurally unvalidated image checkpoint.
      // Existing private Drive files are downloaded and validated in place; they are not regenerated.

      const statusRef = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
      if (!statusRef?.ref) {
        await sendText(env, chatId, "Project approval reference is missing. Saved images are preserved; manual recovery is required.");
        return;
      }
      const continuation = {
        callback_query: { from: { id: Number(userId) }, message: { chat: { id: chatId } }, data: "approve:" + statusRef.ref },
        auto_approved_project: true,
        auto_image_resume: true
      };
      const workflowId = createProductionResumeWorkflowId(nextImage ? "image" : "qc-render", project.project_id, crypto.randomUUID());
      try {
        await env.TELEGRAM_WORKFLOW.create({ id: workflowId, params: { update: continuation } });
        await sendText(env, chatId, nextImage ? ("🔵 Image QC / Drive migration queued. Continuing from scene " + nextImage.scene + " of " + scenes.length + ". Use /status to track progress.") : "🔵 Image QC and render continuation queued. The Master Agent will verify all saved scenes before rendering.");
      } catch (error) {
        if (/already exists|duplicate|workflow.*id/i.test(String(error?.message || error))) {
          await sendText(env, chatId, nextImage ? ("🔵 Image QC continuation is already queued for scene " + nextImage.scene + ". Existing checkpoints are preserved; use /status.") : "🔵 Image QC and render continuation is already queued. Use /status.");
        } else {
          throw error;
        }
      }
      return;
    }
    if (!["script_approved", "production_pack_generating", "production_pack_failed", "production_pack_ready", "voice_generating", "voice_failed", "voice_ready"].includes(project.status)) {
      await sendText(env, chatId, "Production cannot start from the current project stage. Current status: " + project.status + ". Approved script and saved assets are preserved.");
      return;
    }
    const statusRef = await env.DB.prepare("SELECT ref FROM callback_refs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1").bind(project.project_id).first();
    const statusUpdate = { callback_query: { from: { id: Number(userId) }, message: { chat: { id: chatId } }, data: "approve:" + String(statusRef?.ref || "") } };
    // Clear the previous attempt's error so /status reports only the current run.
    project.last_production_error = null;
    project.production = { ...(project.production || {}), last_error: null, status: "generating", last_attempt_started_at: new Date().toISOString() };
    await saveProject(env, project);
    await updateProductionProgress(env, statusUpdate, "🔵 Production retry started — reusing the approved script and saved narration.", project);
    try {
      if (!(Number(project.voice?.duration_seconds) > 0)) {
        project.status = "voice_generating";
        await saveProject(env, project);
        const narration = await generateNarrationAudio(env, project, (message) => updateProductionProgress(env, statusUpdate, "🎙️ " + message, project));
        const sentAudio = await sendAudioFile(env, chatId, narration.audio, narration.filename, "UNTRACED narration | " + project.topic);
        project.voice = { status: "ready", filename: narration.filename, file_id: sentAudio?.audio?.file_id || sentAudio?.document?.file_id || null, file_unique_id: sentAudio?.audio?.file_unique_id || null, bytes: narration.bytes, parts: narration.parts, duration_seconds: narration.duration_seconds, provider: "Gemini TTS", voice: env.GEMINI_TTS_VOICE || "Kore" };
        project.status = "voice_ready";
        await saveProject(env, project);
      }
      project.status = "production_pack_generating";
      project.production = { ...(project.production || {}), status: "generating", started_at: project.production?.started_at || new Date().toISOString() };
      await saveProject(env, project);
      const updated = await generateProductionPack(env, project, (message) => updateProductionProgress(env, statusUpdate, "🖼️ " + message, project));
      await saveProject(env, updated);
      const targetCount = updated.production.target_scene_count || updated.production.scenes.length;
      await updateProductionProgress(env, statusUpdate, "🟢 PRODUCTION PACK COMPLETE\nCharacters: " + updated.production.character_bible.characters.length + "\nLocations: " + (updated.production.character_bible.locations || []).length + "\nScene prompts: " + updated.production.scenes.length + "/" + targetCount + "\nAudio duration: " + updated.voice.duration_seconds + " seconds\nScene count is calculated from the actual narration duration.", updated);
    } catch (error) {
      const failure = {
        stage: "Character and scene preparation",
        message: String(error?.message || error || "Unknown production error").slice(0, 1000),
        code: String(error?.code || error?.httpStatus || error?.name || "production_error").slice(0, 120),
        failed_at: new Date().toISOString(),
        project_status_at_failure: project.status
      };
      const waitingForProvider = /AI providers unavailable|cooling until|rate.?limit|quota exceeded|resource exhausted/i.test(failure.message);
      project.status = "production_pack_failed";
      project.production = { ...(project.production || {}), status: waitingForProvider ? "waiting_for_provider" : "failed", last_error: failure };
      project.last_production_error = failure;
      await saveProject(env, project);
      const statusText = waitingForProvider
        ? "🟡 WAITING FOR FREE AI PROVIDER\nReason: " + failure.message.slice(0, 650) + "\nSaved character bible and scene prompts are preserved. The supervisor will resume from the next missing scene when a free provider cooldown ends. Do not resend /produce."
        : "🔴 PRODUCTION STOPPED\nReason: " + failure.message.slice(0, 700) + "\nSaved script and narration are preserved. Manual review is required before retry.";
      await updateProductionProgress(env, statusUpdate, statusText, project);
    }
    return;
  }
  if (command === "/prompts") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project?.production?.character_bible || !project.production.scenes?.length) {
      await sendText(env, chatId, "No production prompts saved yet. Run /produce after approving a script.");
      return;
    }
    const bible = project.production.character_bible;
    let output = "UNTRACED CHARACTER BIBLE\nProject: " + project.project_id + "\nVisual style: " + bible.visual_style + "\nNegative prompt: " + (bible.global_negative_prompt || "") + "\n\nCHARACTERS\n" + JSON.stringify(bible.characters, null, 2) + "\n\nLOCATIONS\n" + JSON.stringify(bible.locations || [], null, 2);
    for (const scene of project.production.scenes) {
      output += "\n\nSCENE " + scene.scene + " | " + scene.filename + "\n" + (scene.narration_beat || "") + "\n" + scene.image_prompt + "\nNegative: " + (scene.negative_prompt || "");
    }
    await sendText(env, chatId, output);
    return;
  }

  if (command === "/flowpack") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project || !["production_pack_ready", "voice_generating", "voice_failed", "voice_ready", "flow_assets_pending", "images_generating", "images_ready"].includes(project.status)) {
      await sendText(env, chatId, "Complete /produce first. Current project status: " + (project?.status || "no project"));
      return;
    }
    try {
      const manifest = buildFlowManifest(project);
      const filename = `UNTRACED_${project.project_id}_FLOW.json`;
      await sendJsonDocument(env, chatId, manifest, filename,
        `Google Flow manifest ready: ${manifest.scenes.length} scenes and ${manifest.character_bible.characters.length} locked character references. Download this JSON and use it with the UNTRACED desktop Flow connector.`);
      await sendText(env, chatId,
        "FLOW PACK READY\nCharacter Bible + numbered scene prompts exported. Use Google Flow to generate each scene image. On iPhone, download each Flow image, then send it to this Telegram bot as a photo/document with caption 'Scene 3' (replace 3 with its exact scene number). After every missing scene image is received, UNTRACED will save it to your private Google Drive and continue rendering. Existing Drive scene checkpoints are protected; this project is set to Flow-only with no FLUX/Cloudflare image fallback.");
    } catch (error) {
      await sendText(env, chatId, "FLOW PACK ERROR\n" + String(error?.message || error).slice(0, 500));
    }
    return;
  }

  if (command === "/voice") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project || !["production_pack_ready", "voice_failed", "voice_ready"].includes(project.status)) {
      await sendText(env, chatId, "Complete /produce first. Current project status: " + (project?.status || "no project"));
      return;
    }
    project.status = "voice_generating";
    await saveProject(env, project);
    try {
      const result = await generateNarrationAudio(env, project, (message) => sendText(env, chatId, message));
      const sentAudio = await sendAudioFile(env, chatId, result.audio, result.filename, "UNTRACED narration | " + project.topic);
      project.status = "voice_ready";
      project.voice = { status: "ready", filename: result.filename, file_id: sentAudio?.audio?.file_id || sentAudio?.document?.file_id || null, file_unique_id: sentAudio?.audio?.file_unique_id || null, bytes: result.bytes, parts: result.parts, provider: "Gemini TTS", voice: env.GEMINI_TTS_VOICE || "Kore" };
      await saveProject(env, project);
      await sendText(env, chatId, "VOICE READY\nProject: " + project.project_id + "\nAudio delivered above.\nStatus: voice_ready");
    } catch (error) {
      project.status = "voice_failed";
      project.voice = { status: "failed", error: String(error?.message || error).slice(0, 500) };
      await saveProject(env, project);
      throw error;
    }
    return;
  }
  if (command === "/report") {
    const projectId = await getLatestProject(env, userId);
    const project = projectId ? await getProject(env, projectId) : null;
    if (!project) {
      await sendText(env, chatId, "UNTRACED REPORT\nNo active story project found. Send /story to start one.");
      return;
    }
    const progress = calculateProductionProgress(project);
    const eta = buildProjectEta(project);
    const scenes = Array.isArray(project.production?.scenes) ? project.production.scenes : [];
    const target = Number(project.production?.target_scene_count || scenes.length || 0);
    const resource = await usageSummary(env, new Date(), { includeUsers: false });
    await sendText(env, chatId, [
      "🎬 UNTRACED STORY + RESOURCE REPORT",
      "Project: " + String(project.topic || project.project_id),
      "Stage: " + String(project.status || "unknown"),
      "Progress: " + progress.percent + "%",
      ...progress.lines,
      "STORY ETA: " + eta.label,
      ...eta.lines,
      "Workers AI Neurons: " + (project.images?.status === "paused_daily_neuron_limit" ? "daily free allocation exhausted (explicit provider signal)" : "live remaining balance unavailable; no exhaustion signal saved for this project"),
      "Image generation requests: " + (Number(project.images?.generated || 0)) + "/" + (Number(project.images?.total || target)),
      "Scene prompts: " + scenes.filter((scene) => Boolean(scene?.image_prompt)).length + "/" + target,
      "",
      resource
    ].join("\n"));
    return;
  }
  if (command === "/usage" || command === "/admin") {
    if (!admin) { await sendText(env, chatId, "Admin access required."); return; }
    await sendText(env, chatId, await usageSummary(env));
    return;
  }
  if (command === "/status") {
    const projectId = await getLatestProject(env, userId);
    if (!projectId) { await sendText(env, chatId, "No project found yet. Send a topic to begin."); return; }
    const project = await getProject(env, projectId);
    if (!project) { await sendText(env, chatId, "The saved project could not be found."); return; }
    await sendText(env, chatId, `Project: ${project.project_id}\nTopic: ${project.topic}\nStatus: ${project.status}\nProduction scenes: ${project.production?.scenes?.length || 0}/${project.production?.target_scene_count || project.production?.scenes?.length || 0}\nVoice: ${project.voice?.status || "not generated"}\nImages: ${project.images?.generated || 0}/${project.images?.total || 0} (${project.images?.status || "not started"})\nFlow: ${project.flow?.status || "not started"}`);
    return;
  }
  if (command === "/story" || command === "/script") {
    const topic = text.slice(text.split(/\s+/, 1)[0].length).trim();
    await beginStoryWizard(env, chatId, userId, topic);
    return;
  }
  if (text.startsWith("/")) { await sendText(env, chatId, "Unknown command. Send /help to see commands."); return; }
  // Text sent after /start belongs to the persisted setup wizard. Do not let
  // the topic bypass language/duration selection and start generation early.
  if (await hasWizardState(env, userId)) {
    await handleWizardText(env, chatId, userId, text);
    return;
  }
  // Never infer Story Studio from an unscoped plain-text topic. A topic must
  // belong to an explicit Story wizard (/start → Story Studio) or /story command.
  // This fail-closed rule prevents stale/missing Reels state from launching a long story.
  await sendText(env, chatId, "कोणतं Studio निवडायचं ते आधी ठरवूया. /start पाठवून Story Studio किंवा Reels Studio निवड. Story साठी /story <topic> वापर. फक्त topic पाठवल्याने कोणताही project आपोआप सुरू होणार नाही.");
}
async function handleCallback(env, callback) {
  const userId = String(callback?.from?.id || "");
  const callbackId = callback?.id;
  const chatId = Number(callback?.message?.chat?.id || userId);
  const admin = isAdmin(env, userId);
  const callbackData = String(callback?.data || "");
  if (callbackData.startsWith("news_video_")) {
    const [action, projectId] = callbackData.split(":");
    if (!/^[A-Za-z0-9_-]{16,100}$/.test(String(projectId || ""))) {
      await answerCallback(env, callbackId, "Invalid News project reference.");
      return;
    }
    const row = await env.DB.prepare(
      "SELECT project_id, user_id, mode, topic, status FROM commentary_projects WHERE project_id = ?"
    ).bind(projectId).first();
    if (!row || String(row.user_id) !== userId || row.mode !== "news") {
      await answerCallback(env, callbackId, "This News project does not belong to your account.");
      return;
    }
    if (action === "news_video_approve") {
      if (row.status !== "awaiting_video_approval") {
        await answerCallback(env, callbackId, "This News video is no longer awaiting approval.");
        return;
      }
      const now = new Date().toISOString();
      const changed = await env.DB.prepare(
        "UPDATE commentary_projects SET status = 'completed', stage = 'video_approved', progress_percent = 100, updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'awaiting_video_approval'"
      ).bind(now, projectId, userId).run();
      if (!Number(changed?.meta?.changes || 0)) {
        await answerCallback(env, callbackId, "News approval was already processed.");
        return;
      }
      await releaseStudioProjectLock(env.DB, projectId);
      await answerCallback(env, callbackId, "News video approved.");
      await sendText(env, chatId, "✅ News video approved. Private Drive copy is preserved. Publishing remains separate and has not started.");
      return;
    }
    if (action === "news_video_reject") {
      if (row.status !== "awaiting_video_approval") {
        await answerCallback(env, callbackId, "This News video is no longer awaiting review.");
        return;
      }
      const now = new Date().toISOString();
      const changed = await env.DB.prepare(
        "UPDATE commentary_projects SET status = 'cancelled', stage = 'video_rejected_cancelled', progress_percent = 100, updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'awaiting_video_approval'"
      ).bind(now, projectId, userId).run();
      if (!Number(changed?.meta?.changes || 0)) {
        await answerCallback(env, callbackId, "News rejection was already processed.");
        return;
      }
      await releaseStudioProjectLock(env.DB, projectId);
      await answerCallback(env, callbackId, "Rejected — News project cancelled.");
      await sendText(env, chatId, "🛑 News video rejected. As requested, Reject = Cancel. Project is cancelled; existing private Drive MP4 is preserved and no publishing occurred.");
      return;
    }
    if (action === "news_video_regenerate") {
      if (row.status !== "awaiting_video_approval") {
        await answerCallback(env, callbackId, "This News project cannot be regenerated from its current state.");
        return;
      }
      const now = new Date().toISOString();
      await env.DB.prepare(
        "UPDATE commentary_projects SET status = 'approved', stage = 'news_render_queued', progress_percent = 12, last_error = NULL, updated_at = ? WHERE project_id = ? AND user_id = ? AND status IN ('awaiting_video_approval','completed')"
      ).bind(now, projectId, userId).run();
      await answerCallback(env, callbackId, "Regeneration queued for this project.");
      await sendText(env, chatId, "🔁 Previous MP4 remains in Drive. To render a new revision from the same approved script, send /newsrender.");
      return;
    }
    await answerCallback(env, callbackId, "Unknown News video action.");
    return;
  }
  if (callbackData.startsWith("commentary_setup:")) {
    const [, action, value] = callbackData.split(":");
    const setupKey = "commentary-setup:" + userId;
    const stateRow = await env.DB.prepare("SELECT state_json FROM telegram_wizard_states WHERE user_id = ?").bind(setupKey).first();
    let setup = null;
    try { setup = stateRow ? JSON.parse(stateRow.state_json || "{}") : null; } catch {}
    if (!setup || setup.kind !== "commentary") { await answerCallback(env, callbackId, "Setup expired. Send /news or /deep again."); return; }
    if (action === "language" && ["Marathi", "Hindi", "English"].includes(value) && setup.step === "language") {
      setup.language = value; setup.step = "duration";
      await env.DB.prepare("UPDATE telegram_wizard_states SET state_json = ?, updated_at = ? WHERE user_id = ?").bind(JSON.stringify(setup), new Date().toISOString(), setupKey).run();
      await answerCallback(env, callbackId, "Language saved");
      const durationButtons = setup.mode === "news"
        ? [[{ text: "40 sec", callback_data: "commentary_setup:duration:40" }, { text: "60 sec", callback_data: "commentary_setup:duration:60" }, { text: "90 sec", callback_data: "commentary_setup:duration:90" }]]
        : [[{ text: "2 min", callback_data: "commentary_setup:duration:120" }, { text: "3 min", callback_data: "commentary_setup:duration:180" }, { text: "4 min", callback_data: "commentary_setup:duration:240" }]];
      await sendText(env, chatId, "Language: " + value + "\n\n2/2 — Choose target duration:", { inline_keyboard: durationButtons });
      return;
    }
    if (action === "duration" && setup.step === "duration") {
      const seconds = Number(value);
      const allowed = setup.mode === "news" ? [40, 60, 90] : [120, 180, 240];
      if (!allowed.includes(seconds)) { await answerCallback(env, callbackId, "Invalid duration"); return; }
      await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id = ?").bind(setupKey).run();
      await answerCallback(env, callbackId, "Settings saved. Generating script...");
      const request = { mode: setup.mode, topic: setup.topic, sourceNotes: setup.sourceNotes || "", language: setup.language, durationSeconds: seconds };
      const projectId = crypto.randomUUID();
      const lock = await claimStudioProjectLock(env.DB, "news", projectId, userId);
      if (!lock.acquired) {
        const active = lock.active || {};
        await sendText(env, chatId, "⏳ UNTRACED PROJECT LOCK\nThis project ID is already active or owned by another user.\nProject: " + String(active.project_id || projectId) + "\nNo duplicate project was started.");
        return;
      }
      await sendText(env, chatId, "🟡 UNTRACED " + request.mode.toUpperCase() + "\nTopic: " + request.topic + "\nLanguage: " + request.language + "\nTarget: " + seconds + " sec\nGenerating...");
      try {
        const generated = await generateWithFallback(env, buildCommentaryPrompt(request), {
          minWords: Math.max(30, Math.floor(seconds * 2.3 * 0.6)),
          maxOutputTokens: request.mode === "news" ? 1500 : 3000,
          maxAutoWaitMs: 0, maxRetryRounds: 1
        });
        const checked = validateCommentaryScript(generated.text, request.mode, seconds);
        const now = new Date().toISOString();
        await env.DB.prepare("INSERT INTO commentary_projects (project_id, user_id, mode, topic, source_notes, language, duration_seconds, script, word_count, provider, model, status, progress_percent, stage, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'awaiting_approval', 5, 'script_ready', ?, ?)")
          .bind(projectId, userId, request.mode, request.topic, request.sourceNotes, request.language, checked.durationSeconds, generated.text, checked.words, generated.provider || null, generated.usage?.model || null, now, now).run();
        await sendText(env, chatId, "🟢 " + request.mode.toUpperCase() + " SCRIPT READY\nTopic: " + request.topic + "\nLanguage: " + request.language + "\nDuration target: " + seconds + " sec\nWords: " + checked.words + "\nProvider: " + (generated.provider || "unknown") + "\nStatus: awaiting approval\n\n" + generated.text + "\n\nApprove the script to continue.", { inline_keyboard: [[{ text: "✅ Approve script", callback_data: "commentary_approve:" + projectId }, { text: "🔄 Regenerate", callback_data: "commentary_regen:" + projectId }], [{ text: "❌ Reject", callback_data: "commentary_reject:" + projectId }]] });
      } catch (error) {
        const failedAt = new Date().toISOString();
        const message = String(error?.message || error).slice(0, 700);
        try {
          await env.DB.prepare(
            "INSERT INTO commentary_projects (project_id, user_id, mode, topic, source_notes, language, duration_seconds, script, word_count, status, progress_percent, stage, last_error, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, '', 0, 'failed', 0, 'script_generation_failed', ?, ?, ?)"
          ).bind(projectId, userId, request.mode, request.topic, request.sourceNotes, request.language, seconds, message, failedAt, failedAt).run();
        } catch (saveError) {
          console.error("Could not persist News generation failure", saveError);
        }
        await releaseStudioProjectLock(env.DB, projectId);
        await sendText(env, chatId, "🔴 Commentary generation failed.\nProgress: 0%\nError saved. Use /newsstatus to inspect it.\n" + message.slice(0, 350));
      }
      return;
    }
    await answerCallback(env, callbackId, "Complete the current setup step first.");
    return;
  }
  if (await handleStudioMenuCallback(env, callback)) return;
  if (await handleReelSetupCallback(env, callback)) return;
  if (callbackData.startsWith("reel_approve:") || callbackData.startsWith("reel_reject:")) {
    const approved = callbackData.startsWith("reel_approve:");
    const projectId = callbackData.slice(approved ? "reel_approve:".length : "reel_reject:".length);
    const row = await env.DB.prepare(
      "SELECT project_id, user_id, status, drive_file_id, drive_file_name FROM reel_projects WHERE project_id = ? AND user_id = ?"
    ).bind(projectId, userId).first();
    if (!row || row.status !== "awaiting_video_approval" || !row.drive_file_id) {
      await answerCallback(env, callbackId, "Reel preview not found or already reviewed.");
      return;
    }
    const nextStatus = approved ? "video_approved" : "rejected";
    const now = new Date().toISOString();
    const result = await env.DB.prepare(
      "UPDATE reel_projects SET status = ?, updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'awaiting_video_approval'"
    ).bind(nextStatus, now, projectId, userId).run();
    if (!Number(result?.meta?.changes || 0)) {
      await answerCallback(env, callbackId, "Reel was already reviewed.");
      return;
    }
    await releaseStudioProjectLock(env.DB, projectId);
    await answerCallback(env, callbackId, approved ? "Reel approved." : "Reel rejected.");
    await sendText(env, chatId, approved
      ? "✅ REEL APPROVED\nPrivate Drive file: " + String(row.drive_file_name || row.drive_file_id) + "\nStatus: video_approved. Publishing is not started; separate platform metadata and explicit publish approval remain required."
      : "❌ REEL REJECTED\nThe private Drive checkpoint is preserved. No platform publishing occurred.");
    return;
  }
  if (callbackData.startsWith("commentary_approve:") || callbackData.startsWith("commentary_reject:") || callbackData.startsWith("commentary_regen:")) {
    const isRegen = callbackData.startsWith("commentary_regen:");
    const action = callbackData.startsWith("commentary_approve:") ? "approved" : "rejected";
    const prefix = isRegen ? "commentary_regen:" : (action === "approved" ? "commentary_approve:" : "commentary_reject:");
    const projectId = callbackData.slice(prefix.length);
    const row = await env.DB.prepare(
      "SELECT project_id, mode, topic, source_notes, language, duration_seconds, script, status FROM commentary_projects WHERE project_id = ? AND user_id = ?"
    ).bind(projectId, userId).first();
    if (!row || row.status !== "awaiting_approval") {
      await answerCallback(env, callbackId, "Script not found or already reviewed.");
      return;
    }
    if (isRegen) {
      await answerCallback(env, callbackId, "Generating a fresh hook and script...");
      try {
        const request = { mode: row.mode, topic: row.topic, language: row.language, sourceNotes: row.source_notes || "", durationSeconds: Number(row.duration_seconds || (row.mode === "news" ? 40 : 180)) };
        const generated = await generateWithFallback(env, buildCommentaryPrompt(request), {
          minWords: Math.max(30, Math.floor(Number(row.duration_seconds || (row.mode === "news" ? 40 : 180)) * 2.3 * 0.6)),
          maxOutputTokens: row.mode === "news" ? 900 : 2200,
          maxAutoWaitMs: 0,
          maxRetryRounds: 1
        });
        const checked = validateCommentaryScript(generated.text, row.mode, request.durationSeconds);
        const updateResult = await env.DB.prepare(
          "UPDATE commentary_projects SET script = ?, word_count = ?, provider = ?, model = ?, updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'awaiting_approval'"
        ).bind(generated.text, checked.words, generated.provider || null, generated.usage?.model || null, new Date().toISOString(), projectId, userId).run();
        if (!Number(updateResult?.meta?.changes || 0)) {
          await sendText(env, chatId, "This draft was reviewed while regeneration was running. The saved decision was preserved.");
          return;
        }
        await sendText(env, chatId,
          "🔄 FRESH " + row.mode.toUpperCase() + " SCRIPT\nTopic: " + row.topic +
          "\nWords: " + checked.words + "\nProvider: " + (generated.provider || "unknown") +
          "\nStatus: awaiting approval\n\n" + generated.text,
          { inline_keyboard: [[
            { text: "✅ Approve script", callback_data: "commentary_approve:" + projectId },
            { text: "🔄 Regenerate", callback_data: "commentary_regen:" + projectId }
          ], [
            { text: "❌ Reject", callback_data: "commentary_reject:" + projectId }
          ]] }
        );
      } catch (error) {
        await sendText(env, chatId, "🔴 Regeneration failed. The previous draft remains unchanged and awaiting approval.\n" + String(error?.message || error).slice(0, 300));
      }
      return;
    }
    const reviewAt = new Date().toISOString();
    const isNews = row.mode === "news";
    const nextStage = action !== "approved" ? "script_rejected" : (isNews ? "news_render_dispatching" : "render_dispatch_not_connected");
    const updateResult = await env.DB.prepare(
      "UPDATE commentary_projects SET status = ?, progress_percent = ?, stage = ?, last_error = NULL, updated_at = ? WHERE project_id = ? AND user_id = ? AND status = 'awaiting_approval'"
    ).bind(action === "approved" && isNews ? "render_queued" : action, action === "approved" ? 12 : 0, nextStage, reviewAt, projectId, userId).run();
    if (!Number(updateResult?.meta?.changes || 0)) {
      await answerCallback(env, callbackId, "Script was already reviewed.");
      return;
    }
    if (action === "rejected") {
      await releaseStudioProjectLock(env.DB, projectId);
      await answerCallback(env, callbackId, "Commentary script rejected.");
      await sendText(env, chatId, "❌ SCRIPT REJECTED\nTopic: " + row.topic + "\nNo render was started.");
      return;
    }
    if (!isNews) {
      await answerCallback(env, callbackId, "Deep script approved.");
      await sendText(env, chatId, "✅ DEEP SCRIPT APPROVED\nTopic: " + row.topic + "\nDeep rendering remains a separate stage; no Story renderer was started.");
      return;
    }
    try {
      const githubToken = String(env.GITHUB_ACTIONS_TOKEN || "");
      const repository = String(env.GITHUB_REPOSITORY || "pratikpha202-del/untraced-ai-clipper");
      const workflowRef = String(env.GITHUB_WORKFLOW_REF || "main");
      if (!githubToken) throw new Error("Cloudflare Worker secret GITHUB_ACTIONS_TOKEN is missing.");
      let sourceConfig = {};
      try { sourceConfig = JSON.parse(String(row.source_notes || "{}")); } catch {}
      const dispatchData = {
        project_id: projectId, user_id: String(userId), chat_id: String(chatId),
        topic: row.topic, language: row.language || "Marathi",
        duration_seconds: Number(row.duration_seconds || 40), script: String(row.script || ""),
        sources: Array.isArray(sourceConfig.sources) ? sourceConfig.sources : [],
        presenter_url: String(sourceConfig.presenter_url || "")
      };
      const raw = JSON.stringify(dispatchData);
      if (raw.length > 60000) throw new Error("News render payload exceeds GitHub Actions input limit.");
      const compressed = new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer());
      let binary = "";
      for (let offset = 0; offset < compressed.length; offset += 0x8000) binary += String.fromCharCode(...compressed.subarray(offset, offset + 0x8000));
      const payload = "gzip-base64:" + btoa(binary);
      if (payload.length > 65000) throw new Error("Compressed News payload exceeds GitHub Actions input limit.");
      const response = await fetch("https://api.github.com/repos/" + repository + "/actions/workflows/news-cpu-render.yml/dispatches", {
        method: "POST",
        headers: {
          "accept": "application/vnd.github+json", "authorization": "Bearer " + githubToken,
          "x-github-api-version": "2022-11-28", "content-type": "application/json",
          "user-agent": "UNTRACED-Cloudflare-Worker"
        },
        body: JSON.stringify({ ref: workflowRef, inputs: { project_id: projectId, user_id: String(userId), chat_id: String(chatId), payload } })
      });
      if (!response.ok) throw new Error("GitHub Actions dispatch failed (" + response.status + "): " + (await response.text()).slice(0, 300));
      await env.DB.prepare("UPDATE commentary_projects SET stage = 'news_render_queued', updated_at = ? WHERE project_id = ? AND status = 'render_queued'")
        .bind(new Date().toISOString(), projectId).run();
      await answerCallback(env, callbackId, "News render queued.");
      await sendText(env, chatId,
        "✅ NEWS SCRIPT APPROVED — CPU RENDER QUEUED\nTopic: " + row.topic +
        "\nProject: " + projectId +
        "\nSeparate News runner started. It will stop safely if licensed footage or the approved presenter asset is missing; Story rigs/renderer will not be used."
      );
    } catch (error) {
      const message = String(error?.message || error).slice(0, 500);
      await env.DB.prepare("UPDATE commentary_projects SET status = 'failed', progress_percent = 12, stage = 'news_render_dispatch_failed', last_error = ?, updated_at = ? WHERE project_id = ? AND status = 'render_queued'")
        .bind(message, new Date().toISOString(), projectId).run();
      await answerCallback(env, callbackId, "News render dispatch failed.");
      await sendText(env, chatId, "🔴 NEWS RENDER DISPATCH FAILED\n" + message + "\nNo Story renderer was started.");
    }
    return;
  }
  if (callbackData.startsWith("clean_confirm:")) {
    if (!admin) { await answerCallback(env, callbackId, "Admin only."); return; }
    if (callback?.message?.chat?.type !== "private" || String(chatId) !== String(userId)) {
      await answerCallback(env, callbackId, "Use the Admin private chat."); return;
    }
    const token = callbackData.slice("clean_confirm:".length);
    try {
      const result = await confirmAdminCleanup(env, userId, chatId, token);
      if (!result.confirmed) {
        await answerCallback(env, callbackId, result.reason === "active_publish" ? "An upload is still in-flight; verify it first." : "Confirmation expired or already used.");
        await sendText(env, chatId, result.reason === "active_publish"
          ? "Cleanup paused: an upload is still uploading or has unknown status. Check the remote platform first; no project data was cleared."
          : "Cleanup confirmation expired or was already used. Run /clean to create a fresh preview.");
        return;
      }
      await answerCallback(env, callbackId, "Cleanup completed.");
      await sendText(env, chatId,
        "✅ SAFE CLEANUP COMPLETE\nProjects cleared: " + result.projects_cleared +
        "\nNews/Deep drafts cleared: " + Number(result.commentary_projects_cleared || 0) +
        "\nReusable character asset sets preserved: " + result.reusable_character_asset_sets_preserved +
        "\nTemporary private Drive media deleted: " + result.temporary_drive_files_deleted +
        (result.drive_cleanup_failures?.length ? "\nDrive cleanup needs attention for " + result.drive_cleanup_failures.length + " project(s); no rig assets were targeted." : "") +
        "\nUnknown/in-flight and published upload records: preserved\nConnections and bot settings: untouched." +
        "\nAny already-running stage is stopped at its next durable checkpoint."
      );
    } catch (error) {
      await answerCallback(env, callbackId, "Cleanup failed; inspect Admin logs.");
      await sendText(env, chatId, "Cleanup failed. Do not retry repeatedly; nothing beyond completed idempotent steps is assumed. " + String(error?.message || error).slice(0, 220));
    }
    return;
  }
  if (callbackData.startsWith("clean_cancel:")) {
    if (!admin) { await answerCallback(env, callbackId, "Admin only."); return; }
    if (callback?.message?.chat?.type !== "private" || String(chatId) !== String(userId)) {
      await answerCallback(env, callbackId, "Use the Admin private chat."); return;
    }
    await env.DB.prepare("DELETE FROM cleanup_confirmations WHERE token = ? AND admin_user_id = ? AND chat_id = ? AND consumed_at IS NULL")
      .bind(callbackData.slice("clean_cancel:".length), userId, String(chatId)).run();
    await answerCallback(env, callbackId, "Cleanup cancelled. No data changed.");
    return;
  }
  if (String(callback?.data || "") === "access:youtube") {
    if (admin) { await answerCallback(env, callbackId, "Admin accounts do not need social verification."); return; }
    try {
      const authorizationUrl = await createYoutubeAuthorizationUrl(env, userId);
      await sendText(env, chatId, "Connect the Google account that is subscribed to UNTRACED. We request read-only access to your YouTube subscriptions. We do not receive your Google password, and the access token is used only for this check.", {
        inline_keyboard: [[{ text: "Continue with Google", url: authorizationUrl }]]
      });
      await answerCallback(env, callbackId, "Secure Google verification link created.");
    } catch (error) {
      await answerCallback(env, callbackId, "YouTube OAuth is not configured yet.");
      await sendText(env, chatId, "YouTube verification setup is incomplete. Please use Request Admin Approval for now. Admin setup required: Google OAuth client credentials, redirect URI, and target YouTube channel ID.");
    }
    return;
  }
  if (String(callback?.data || "") === "access:youtube") {
    if (admin) { await answerCallback(env, callbackId, "Admin accounts do not need social verification."); return; }
    try {
      const authorizationUrl = await createYoutubeAuthorizationUrl(env, userId);
      await sendText(env, chatId, "Connect the Google account that is subscribed to UNTRACED. We request read-only access to your YouTube subscriptions. We do not receive your Google password, and the access token is used only for this check.", {
        inline_keyboard: [[{ text: "Continue with Google", url: authorizationUrl }]]
      });
      await answerCallback(env, callbackId, "Secure Google verification link created.");
    } catch (error) {
      await answerCallback(env, callbackId, "YouTube OAuth is not configured yet.");
      await sendText(env, chatId, "YouTube verification setup is incomplete. Please use Request Admin Approval for now. Admin setup required: Google OAuth client credentials, redirect URI, and target YouTube channel ID.");
    }
    return;
  }
  if (String(callback?.data || "") === "access:request") {
    if (admin) { await answerCallback(env, callbackId, "Admin accounts do not need user approval."); return; }
    await submitAdminApprovalRequest(env, chatId, callback.from || {});
    await answerCallback(env, callbackId, "Admin approval request sent.");
    return;
  }
  if (!admin) {
    const access = await ensureUserAccess(env, userId);
    if (!canUseBot(access)) {
      await answerCallback(env, callbackId, "Bot access is pending. Use /start to see your options.");
      return;
    }
  }
  const handled = await handleWizardCallback(env, callback, (chatId, userId, requestText) => createOrUpdateScript(env, chatId, userId, requestText));
  if (handled) return;
  const [action, ref, variant, revisionToken] = String(callback?.data || "").split(":");
  const refRow = ref ? await env.DB.prepare("SELECT project_id FROM callback_refs WHERE ref = ?").bind(ref).first() : null;
  const projectId = refRow?.project_id || null;
  if (!projectId) { await answerCallback(env, callbackId, "Project reference not found. Send the story request again."); return; }
  const project = await getProject(env, projectId);
  if (!project) { await answerCallback(env, callbackId, "Saved project not found."); return; }
  if (String(project.owner_user_id || "") !== userId) {
    await answerCallback(env, callbackId, "This project belongs to another Telegram account.");
    return;
  }
  if (action === "publish_confirm") {
    if (project.status !== "metadata_approved" || project.metadata?.status !== "approved" ||
        !allMetadataApproved(project.metadata?.platforms, project)) {
      await answerCallback(env, callbackId, "All video and metadata approvals are required first.");
      return;
    }
    if (!projectVisualQcPassed(project)) {
      await answerCallback(env, callbackId, "Publishing remains locked until visual QC passes.");
      await sendText(env, chatId, "This preview has deferred visual QC. Finish image + rig visual QC first; no upload was started.");
      return;
    }
    project.publish = { ...(project.publish || {}), user_approved_at: new Date().toISOString(), user_approved_by: userId };
    await saveProject(env, project);
    await answerCallback(env, callbackId, "Final publish approved. Starting the approved YouTube uploads.");
    return handleCallback(env, { ...callback, data: "publish_youtube:" + ref, id: null });
  }
  if (action === "publish_youtube") {
    if (!hasExplicitPublishApproval(project, userId)) {
      await answerCallback(env, callbackId, "Final Publish approval is required. Nothing was uploaded.");
      await sendText(env, chatId, "All approvals are saved. Tap the separate APPROVE PUBLISH button or send /publish to review it.");
      return;
    }
    if (!projectVisualQcPassed(project)) {
      await answerCallback(env, callbackId, "Publishing remains locked until visual QC passes.");
      await sendText(env, chatId, "This preview has deferred visual QC. Finish image + rig visual QC first; no upload was started.");
      return;
    }
    if (project.status !== "metadata_approved" || project.metadata?.status !== "approved") {
      await answerCallback(env, callbackId, "All video and metadata approvals are required first.");
      return;
    }
    const variants = project.render?.variants || {};
    const targets = platformMetadataForProject(project)
      .filter((item) => ["youtube_shorts", "youtube_long"].includes(item.key))
      .map((item) => ({ platform: item.key, aspect: item.video, metadata: project.metadata.platforms?.[item.key] }));
    if (!targets.length) {
      await answerCallback(env, callbackId, "No supported YouTube destination is selected for this project.");
      return;
    }
    await answerCallback(env, callbackId, "YouTube publishing started. Keep this chat open for results.");
    await sendText(env, chatId, "UNTRACED YOUTUBE PUBLISHING\nStarting " + targets.length + " approved YouTube destination(s). Each destination is tracked separately to prevent duplicate retries.");
    let successes = 0;
    for (const target of targets) {
      const fileId = variants[target.aspect]?.drive_file_id;
      if (!fileId || !target.metadata) {
        await sendText(env, chatId, target.platform + ": FAILED — approved video or metadata is missing.");
        continue;
      }
      const idempotencyKey = project.project_id + ":" + target.platform;
      let job = await env.DB.prepare("SELECT status, remote_url, remote_id FROM publishing_jobs WHERE idempotency_key = ?").bind(idempotencyKey).first();
      if (job?.status === "published") {
        successes += 1;
        await sendText(env, chatId, target.platform + ": ALREADY PUBLISHED\n" + (job.remote_url || ""));
        continue;
      }
      if (job?.status === "uploading" || job?.status === "unknown") {
        await sendText(env, chatId, target.platform + ": STATUS UNKNOWN — a previous upload may have reached YouTube. Check YouTube Studio before retrying; duplicate upload is blocked.");
        continue;
      }
      const now = new Date().toISOString();
      if (job) {
        await env.DB.prepare("UPDATE publishing_jobs SET status = 'uploading', error = NULL, updated_at = ? WHERE idempotency_key = ? AND status = 'failed'")
          .bind(now, idempotencyKey).run();
      } else {
        await env.DB.prepare("INSERT OR IGNORE INTO publishing_jobs (job_id, project_id, user_id, platform, idempotency_key, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'uploading', ?, ?)")
          .bind(project.project_id + "_" + target.platform, project.project_id, userId, target.platform, idempotencyKey, now, now).run();
      }
      job = await env.DB.prepare("SELECT status, remote_url FROM publishing_jobs WHERE idempotency_key = ?").bind(idempotencyKey).first();
      if (job?.status !== "uploading") {
        await sendText(env, chatId, target.platform + ": Upload is already being processed or needs manual status verification. No duplicate request was sent.");
        continue;
      }
      try {
        const result = await publishYoutubeDriveVideo(env, userId, fileId, target.metadata);
        await env.DB.prepare("UPDATE publishing_jobs SET status = 'published', remote_id = ?, remote_url = ?, error = NULL, updated_at = ? WHERE idempotency_key = ?")
          .bind(result.video_id, result.url, new Date().toISOString(), idempotencyKey).run();
        successes += 1;
        await sendText(env, chatId, target.platform + ": PUBLISHED (" + result.privacy_status + ")\n" + result.url);
      } catch (error) {
        await env.DB.prepare("UPDATE publishing_jobs SET status = 'failed', error = ?, updated_at = ? WHERE idempotency_key = ?")
          .bind(String(error?.message || error).slice(0, 700), new Date().toISOString(), idempotencyKey).run();
        await sendText(env, chatId, target.platform + ": FAILED\n" + String(error?.message || error).slice(0, 500) + "\nYou can use /publish to retry only failed destinations.");
      }
    }
    const publishedRows = await env.DB.prepare(
      "SELECT platform,status,remote_url,updated_at,error FROM publishing_jobs WHERE project_id = ? ORDER BY platform"
    ).bind(project.project_id).all();
    const publishLines = (publishedRows.results || []).map((row) =>
      "• " + row.platform + ": " + String(row.status || "unknown").toUpperCase()
      + (row.remote_url ? "\n  " + row.remote_url : "")
      + (row.updated_at ? "\n  Updated: " + row.updated_at : "")
      + (row.error ? "\n  Error: " + String(row.error).slice(0, 180) : "")
    );
    const resources = await usageSummary(env, new Date(), { includeUsers: false });
    await sendText(env, chatId, [
      "🎬 UNTRACED FINAL UPLOAD REPORT",
      "Story: " + String(project.topic || project.project_id),
      "YouTube destinations published in this run: " + successes + "/" + targets.length,
      "",
      "UPLOAD RESULTS (all recorded destinations)",
      ...(publishLines.length ? publishLines : ["No platform upload records found."]),
      "",
      resources
    ].join("\n"));
    return;
  }
  if (action === "meta_approve" || action === "meta_edit") {
    const item = platformMetadataForProject(project).find((entry) => entry.key === variant);
    if (!item || project.status !== "awaiting_metadata_approval" || project.metadata?.status !== "awaiting_approval") {
      await answerCallback(env, callbackId, "Metadata review is not active for this platform.");
      return;
    }
    const metadata = project.metadata.platforms?.[variant];
    if (!metadata) { await answerCallback(env, callbackId, "Platform metadata not found."); return; }
    if (action === "meta_edit") {
      project.metadata.edit_request = variant;
      await saveProject(env, project);
      await answerCallback(env, callbackId, "Send revised caption text.");
      await sendText(env, chatId, "EDIT " + item.label + "\nSend the new caption/description text in your next message. Other fields will stay unchanged.", { force_reply: true, input_field_placeholder: "Type revised caption or description" });
      return;
    }
    if (metadata.status === "approved") {
      await answerCallback(env, callbackId, item.label + " is already approved.");
      return;
    }
    metadata.status = "approved";
    metadata.approved_at = new Date().toISOString();
    const complete = allMetadataApproved(project.metadata.platforms, project);
    if (complete) {
      project.metadata.status = "approved";
      project.metadata.approved_at = new Date().toISOString();
      project.status = "metadata_approved";
    }
    await saveProject(env, project);
    await answerCallback(env, callbackId, item.label + " metadata approved.");
    if (complete) {
      const variants = project.render?.variants || {};
      const [youtubeConnection, driveConnection] = await Promise.all([
        env.DB.prepare("SELECT user_id FROM youtube_publish_tokens WHERE user_id = ?").bind(userId).first(),
        env.DB.prepare("SELECT user_id FROM google_drive_tokens WHERE user_id = ?").bind(userId).first()
      ]);
      const requiredAspects = requiredRenderAspects(project);
      const requiredFilesReady = requiredAspects.every((aspect) => Boolean(variants[aspect]?.drive_file_id));
      if (project.render?.status === "approved" && youtubeConnection && driveConnection && requiredFilesReady) {
        await sendText(env, chatId,
          "✅ All selected metadata packs are approved. Video approval and metadata review are saved. Publishing remains stopped until your separate final approval.",
          { inline_keyboard: [[{ text: "APPROVE PUBLISH", callback_data: "publish_confirm:" + ref }]] }
        );
      } else {
        await sendText(env, chatId, "All selected metadata packs are approved. The approved Drive output or publishing connections are not ready yet. Check /connections and use /repairrender if a private Drive copy is missing. Nothing will upload automatically.");
      }
    } else {
      await sendText(env, chatId, item.label + " metadata approved. Please review the remaining selected destinations.");
    }
    return;
  }
  if (action === "variant_approve" || action === "variant_reject") {
    const aspect = ({ "916": "9:16", "169": "16:9", "45": "4:5" })[variant];
    if (!aspect || !requiredRenderAspects(project).includes(aspect)) {
      await answerCallback(env, callbackId, "This output format is not part of the approved project profile.");
      return;
    }
    if (project.status !== "awaiting_video_approval") {
      await answerCallback(env, callbackId, "This video revision is no longer awaiting review.");
      return;
    }
    const revision = Number(revisionToken || 0);
    const activeRevision = Number(project.render?.revision || 1);
    if (!revision || revision !== activeRevision) {
      await answerCallback(env, callbackId, "This is an older video revision. Its approval is invalid.");
      return;
    }
    project.render = { ...(project.render || {}), variants: { ...(project.render?.variants || {}) } };
    const current = project.render.variants[aspect] || {};
    if (Number(current.revision || activeRevision) !== activeRevision ||
        current.status === "approved" || current.status === "rejected") {
      await answerCallback(env, callbackId, "This video revision was already reviewed or replaced.");
      return;
    }
    if (action === "variant_approve") {
      const approvedAt = new Date().toISOString();
      project.render.variants[aspect] = {
        ...current, revision: activeRevision, status: "approved", approved_at: approvedAt,
        telegram_video_file_id: String(callback?.message?.video?.file_id || current.telegram_video_file_id || ""),
        telegram_video_file_unique_id: String(callback?.message?.video?.file_unique_id || current.telegram_video_file_unique_id || ""),
        telegram_message_id: Number(callback?.message?.message_id || current.telegram_message_id || 0)
      };
      const requiredAspects = requiredRenderAspects(project);
      const allRequiredApproved = requiredAspects.every((requiredAspect) =>
        project.render.variants[requiredAspect]?.status === "approved" &&
        Number(project.render.variants[requiredAspect]?.revision || 0) === activeRevision
      );
      if (allRequiredApproved) {
        project.status = project.content_mode === "reel_creator" ? "completed" : "video_approved";
        project.render.status = "approved";
        project.render.approval_scope = requiredAspects.length === 1 ? "single_video_output" : "multiple_video_outputs";
        project.render.approved_at = approvedAt;
        if (project.content_mode === "reel_creator") {
          project.reel_creator = { ...(project.reel_creator || {}), status: "completed", approved_at: approvedAt };
        }
      }
      await saveProject(env, project);
      if (allRequiredApproved) await releaseStudioProjectLock(env.DB, project.project_id);
      await answerCallback(env, callbackId, aspect + " video approved for revision " + activeRevision + ".");
      if (allRequiredApproved && project.content_mode === "reel_creator") {
        const driveId = project.render.variants[aspect]?.drive_file_id || "";
        const driveUrl = driveId ? "https://drive.google.com/file/d/" + driveId + "/view" : "";
        await sendText(env, chatId, "✅ REEL APPROVED — final 9:16 video is ready.\nProject: " + project.project_id +
          (driveUrl ? "\nPrivate Drive file: " + driveUrl : "\nThe preview is approved; check /studio for the saved project."));
      } else {
        await sendText(env, chatId, allRequiredApproved
          ? "✅ All required video outputs approved for the same revision. Publishing remains gated by the separate publishing checks."
          : "✅ " + aspect + " approved. The remaining required output(s) still need approval for revision " + activeRevision + ".");
      }
    } else {
      const cancelledAt = new Date().toISOString();
      project.render.variants[aspect] = { ...current, revision: activeRevision, status: "rejected", rejected_at: cancelledAt };
      project.status = "cancelled";
      project.cancelled_at = cancelledAt;
      project.cancelled_by = String(userId);
      project.cancellation_reason = "final_video_rejected";
      project.render.status = "cancelled";
      project.render.cancelled_at = cancelledAt;
      project.render.feedback_request = null;
      if (project.production) project.production.status = "cancelled";
      if (project.series?.enabled) project.series.status = "cancelled";
      await saveProject(env, project);
      await env.DB.prepare("DELETE FROM production_workflow_locks WHERE project_id = ?").bind(project.project_id).run();
      await releaseStudioProjectLock(env.DB, project.project_id);
      await answerCallback(env, callbackId, "Video rejected — project cancelled.");
      await sendText(env, chatId,
        "🛑 " + aspect + " video rejected. Project cancelled. No reason or changes are needed. To make a different version, start a fresh project.");
    }
    return;
  }
  if (action === "video_approve" || action === "video_reject") {
    if (project.status !== "awaiting_video_approval") {
      await answerCallback(env, callbackId, "This final video is no longer awaiting review.");
      return;
    }
    if (action === "video_approve") {
      project.status = "video_approved";
      project.render = { ...(project.render || {}), status: "approved", approved_at: new Date().toISOString() };
      await saveProject(env, project);
      await releaseStudioProjectLock(env.DB, project.project_id);
      await answerCallback(env, callbackId, "Final video approved.");
      await sendText(env, chatId, "✅ Final video approved. Automatic YouTube/Instagram publishing is not connected yet; the approved MP4 is ready for the publishing integration.");
    } else {
      const cancelledAt = new Date().toISOString();
      project.status = "cancelled";
      project.cancelled_at = cancelledAt;
      project.cancelled_by = String(userId);
      project.cancellation_reason = "final_video_rejected";
      project.render = { ...(project.render || {}), status: "cancelled", rejected_at: cancelledAt, cancelled_at: cancelledAt, feedback_request: null };
      if (project.production) project.production.status = "cancelled";
      if (project.series?.enabled) project.series.status = "cancelled";
      await saveProject(env, project);
      await env.DB.prepare("DELETE FROM production_workflow_locks WHERE project_id = ?").bind(project.project_id).run();
      await releaseStudioProjectLock(env.DB, project.project_id);
      await answerCallback(env, callbackId, "Final video rejected — project cancelled.");
      await sendText(env, chatId, "🛑 Final video rejected. Project cancelled. No reason or changes are needed. To make a different version, start a fresh project.");
    }
    return;
  }
  if (action === "approve" || action === "reject") {
    if (!canReviewScript(project)) {
      await answerCallback(env, callbackId, "This script review is no longer active. Open the latest script message.");
      return;
    }
    if (action === "reject") {
      const cancelledAt = new Date().toISOString();
      cancelProjectForScriptRejection(project, userId, cancelledAt);
      await saveProject(env, project);
      await env.DB.prepare("DELETE FROM production_workflow_locks WHERE project_id = ?").bind(project.project_id).run();
      await releaseStudioProjectLock(env.DB, project.project_id);
      await answerCallback(env, callbackId, "Script rejected — project cancelled.");
      await sendText(env, chatId, project.content_mode === "reel_creator"
        ? "🛑 Reel script rejected. Project cancelled; production will not start. Existing Drive assets are preserved. Send /reels to start a fresh Reel."
        : "🛑 Script rejected. Project directly cancelled; production will not start. Existing Drive files are preserved. Start a fresh /story when ready.");
      return;
    }
    project.script = { ...project.script, status: "approved", approved_at: new Date().toISOString() };
    if (project.content_mode === "reel_creator") {
      // The current Master/Scene Agent workflow is Story-only. Never feed a
      // short Reel into estimateSceneCount(..., 7, ...) or the 16:9 Story pipeline.
      project.status = "reel_script_approved_waiting_for_pipeline";
      project.reel_creator = {
        ...(project.reel_creator || {}),
        status: "script_approved_waiting_for_dedicated_reel_pipeline",
        script_approved_at: new Date().toISOString()
      };
      await saveProject(env, project);
      await releaseStudioProjectLock(env.DB, project.project_id);
      await answerCallback(env, callbackId, "Reel script approved. Story workflow was not started.");
      await sendText(env, chatId,
        "✅ REEL SCRIPT APPROVED\nProject: " + project.project_id +
        "\nStatus: reel_script_approved_waiting_for_pipeline" +
        "\n\n⚠️ Dedicated Topic/Script → Reel production is not yet connected end-to-end. I have safely stopped the Story Engine from taking over this Reel. No 5–7 minute Story, 56-scene storyboard or 16:9 render has been started. The approved Reel script is saved; video production remains pending.");
      return;
    }
    project.status = "script_approved";
    if (project.series?.enabled) {
      const partIndex = Number(project.series.current_part || 1) - 1;
      if (project.series.parts?.[partIndex]) {
        project.series.parts[partIndex] = {
          ...project.series.parts[partIndex],
          script_status: "approved", status: "in_progress"
        };
      }
    }
    if (project.trend_radar) {
      project.trend_radar.script_status = "approved";
      project.trend_radar.editorial_status = "approved";
      project.trend_radar.production_queued = true;
      project.trend_radar.reviewed_at = new Date().toISOString();
    }
    await saveProject(env, project);
    await answerCallback(env, callbackId, "Script approved. Automatic production is starting now.");
    await updateProductionProgress(env, { callback_query: callback }, "⏳ Script approved — starting automatic production…");
    return;
  }
  if (action === "regen") {
    if (project.status !== "script_awaiting_approval" || project.script?.status !== "awaiting_approval") {
      await answerCallback(env, callbackId, "Only the current pending script can be regenerated. This project is already cancelled or approved.");
      return;
    }
    await answerCallback(env, callbackId, "Regenerating and replacing the current script...");
    if (project.content_mode === "reel_creator") {
      await regenerateReelCreatorScript(env, chatId, userId, project);
      return;
    }
    const language = project.script?.language || "English";
    const duration = project.script?.target_duration || String(project.script?.target_minutes || 8);
    await createOrUpdateScript(env, chatId, userId, `/story ${project.topic} | ${language} | ${duration}`, project);
    return;
  }
  await answerCallback(env, callbackId, "Unknown action.");
}
export async function markProductionFailure(env, update, stage, error) {
  const callback = update?.callback_query;
  const ref = String(callback?.data || "").split(":")[1] || "";
  const chatId = Number(callback?.message?.chat?.id || callback?.from?.id || update?.message?.chat?.id || 0);
  if (!ref) return { saved: false, chatId };
  const row = await env.DB.prepare("SELECT project_id FROM callback_refs WHERE ref = ?").bind(ref).first();
  if (!row?.project_id) return { saved: false, chatId };
  const project = await getProject(env, row.project_id);
  if (!project || String(project.owner_user_id || "") !== String(callback?.from?.id || "")) return { saved: false, chatId };
  const failure = {
    stage: String(stage || "production").slice(0, 80),
    message: String(error?.message || error || "Unknown error").slice(0, 1000),
    code: String(error?.code || error?.httpStatus || error?.name || "production_error").slice(0, 120),
    failed_at: new Date().toISOString(),
    project_status_at_failure: project.status
  };
  const failureMessage = String(error?.message || error || "").toLowerCase();
  const failureStatus = Number(error?.status || error?.httpStatus || error?.response?.status || 0);
  const retryableNarrationFailure = /narration audio generation/i.test(String(stage || "")) &&
    (/too many requests|retry after|rate.?limit|quota exceeded|resource exhausted|http\s*429|temporar(?:y|ily)|timeout|timed out|service unavailable|overloaded/.test(failureMessage) || failureStatus === 429);
  const retryableSceneFailure = /scene prompt generation/i.test(String(stage || "")) &&
    project.production?.scene_status === "generating" &&
    ([429, 500, 502, 503, 504, 524].includes(failureStatus) ||
      /ai providers unavailable|cooling until|rate.?limit|quota exceeded|resource exhausted|temporar(?:y|ily)|network|fetch failed|socket|timeout|timed out|connection reset|service unavailable|overloaded|http 429/.test(failureMessage));
  if (retryableNarrationFailure) {
    project.status = "voice_failed";
    project.voice = { ...(project.voice || {}), status: "failed", last_error: failure.message };
  }
  project.production = {
    ...(project.production || {}),
    status: retryableSceneFailure ? "waiting_for_provider" : retryableNarrationFailure ? "waiting_for_voice_provider" : "failed",
    last_error: failure,
    ...((retryableSceneFailure || retryableNarrationFailure) ? {
      automatic_retry: {
        status: "scheduled",
        reason: failure.message,
        checkpoint: retryableNarrationFailure ? "narration_audio" : "next_missing_scene",
        updated_at: new Date().toISOString()
      }
    } : {})
  };
  project.last_production_error = failure;
  await saveProject(env, project);
  return { saved: true, chatId, projectId: project.project_id, failure };
}

export async function clearProductionFailure(env, update) {
  const callback = update?.callback_query;
  const ref = String(callback?.data || "").split(":")[1] || "";
  if (!ref) return { cleared: false };
  const row = await env.DB.prepare("SELECT project_id FROM callback_refs WHERE ref = ?").bind(ref).first();
  if (!row?.project_id) return { cleared: false };
  const project = await getProject(env, row.project_id);
  if (!project || String(project.owner_user_id || "") !== String(callback?.from?.id || "")) return { cleared: false };
  if (project.production?.last_error || project.last_production_error) {
    project.production = { ...(project.production || {}), status: "running", last_error: null };
    project.last_production_error = null;
    await saveProject(env, project);
  }
  return { cleared: true };
}

export async function runDailyIndiaTrendScan(env, dayKey) {
  const ownerId = String(adminUserId(env) || "");
  if (!ownerId) throw new Error("Admin Telegram user ID is not configured; cannot deliver the daily trend digest.");
  const trends = await fetchIndiaTopTrends();
  const chatId = Number(ownerId);
  if (!trends.length) {
    await sendText(env, chatId, "UNTRACED INDIA TREND RADAR\nNo current topics could be verified from the free Google Trends India feed. No Top 5 or scripts were fabricated.");
    return { scanned: 0, scripts: 0 };
  }
  await sendText(env, chatId,
    "UNTRACED INDIA TREND RADAR — INDIA TOP 5\n" +
    "Scan date: " + dayKey + " (Asia/Kolkata)\n" +
    "Source coverage: Google Trends Trending Now RSS, India (one free public source)\n" +
    "Topics found: " + trends.length + "\n" +
    "Preparing sourced Hindi script drafts. Each script requires your approval; nothing is auto-published."
  );
  let scripts = 0;
  const failures = [];
  for (const trend of trends) {
    const evidence = [
      "Trend topic: " + trend.topic,
      "Source: " + trend.source,
      "Canonical source URL: " + trend.source_url,
      "Observed at: " + trend.observed_at,
      "Source updated at: " + (trend.source_updated_at || "not supplied"),
      "Google displayed traffic label: " + (trend.traffic_label || "not supplied"),
      "Interpretation limit: this is a single-source Google Trends signal, not proof of national audience size or a verified news fact."
    ];
    for (const news of trend.news_evidence || []) {
      evidence.push("Related coverage title: " + (news.title || "not supplied") +
        " | publisher: " + (news.source || "not supplied") + " | URL: " + news.url);
    }
    try {
      await createOrUpdateScript(
        env,
        chatId,
        ownerId,
        "/story " + trend.topic + " | Hindi | 8",
        null,
        null,
        { ...trend, scan_day: dayKey, research_context: evidence.join("\n") }
      );
      scripts += 1;
    } catch (error) {
      const reason = String(error?.message || error).slice(0, 240);
      failures.push({ topic: trend.topic, reason });
      await sendText(env, chatId, "Trend script failed for " + trend.topic + ": " + reason);
    }
  }
  await sendText(env, chatId,
    "India trend scan finished: " + trends.length + " topics found; " + scripts +
    " scripts ready for approval; " + failures.length + " failed. Approve only the scripts you want produced."
  );
  return { scanned: trends.length, scripts, failures };
}

export async function advanceApprovedSeriesPart(env, update) {
  const callback = update?.callback_query;
  const action = String(callback?.data || "").split(":")[0];
  if (!["video_approve", "variant_approve"].includes(action)) return { skipped: true, reason: "not a video approval action" };
  const ref = String(callback?.data || "").split(":")[1] || "";
  if (!ref) return { skipped: true, reason: "missing project reference" };
  const refRow = await env.DB.prepare("SELECT project_id FROM callback_refs WHERE ref = ?").bind(ref).first();
  if (!refRow?.project_id) return { skipped: true, reason: "project reference not found" };
  const approvedProject = await getProject(env, refRow.project_id);
  if (!approvedProject || approvedProject.status !== "video_approved" || !approvedProject.series?.enabled) {
    return { skipped: true, reason: "series part is not fully video-approved" };
  }
  const seriesId = String(approvedProject.series.series_id || approvedProject.series_root_project_id || approvedProject.project_id);
  const root = await getProject(env, seriesId);
  if (!root?.series?.enabled || !Array.isArray(root.series.parts)) {
    return { skipped: true, reason: "series root checkpoint is missing" };
  }
  if (root.series.status === "completed") return { skipped: true, already_completed: true };
  const partNumber = Number(approvedProject.series.current_part || 1);
  const current = root.series.parts.find((part) => Number(part.part_number) === partNumber);
  if (!current) throw new Error("Series part checkpoint is missing for approved part " + partNumber + ".");
  const imagesPassed = approvedProject.images?.qc?.status === "passed" &&
    (approvedProject.production?.scenes || []).length > 0 &&
    approvedProject.production.scenes.every((scene) => scene?.drive_file_id && scene?.qc?.status === "passed");
  if (approvedProject.script?.status !== "approved" || approvedProject.voice?.status !== "ready" ||
      !imagesPassed || approvedProject.render?.status !== "approved") {
    await sendText(env, Number(callback?.message?.chat?.id || callback?.from?.id || 0),
      "Part " + partNumber + " अजून सर्व gates पूर्ण करत नाही. Script approval, audio ready, image QC pass आणि final video approval आवश्यक आहेत. पुढचा Part थांबवला आहे.");
    return { blocked: true, reason: "part_completion_gates_not_met" };
  }
  current.status = "complete";
  current.script_status = "approved";
  current.audio_status = "ready";
  current.video_status = "approved";
  current.completed_at = new Date().toISOString();
  current.completed_project_id = approvedProject.project_id;
  root.series.current_part = partNumber;
  const total = Number(root.series.total_parts || root.series.parts.length);
  if (partNumber < total && !canStartNextSeriesPart(root.series, partNumber)) {
    throw new Error("Series sequencer refused to start the next part because the previous part is not fully complete.");
  }
  if (partNumber >= total) {
    root.series.status = "completed";
    root.status = "completed";
    root.series.completed_at = current.completed_at;
    await saveProject(env, root);
    await sendText(env, Number(callback?.message?.chat?.id || callback?.from?.id || 0),
      "🏁 Connected series complete! सर्व " + total + " Parts चे स्वतंत्र script, audio आणि approved video checkpoints पूर्ण झाले.");
    return { completed: true, total_parts: total };
  }
  const nextNumber = partNumber + 1;
  const next = root.series.parts.find((part) => Number(part.part_number) === nextNumber);
  if (!next) throw new Error("Next series part record is missing.");
  if (next.child_project_id) {
    const existingChild = await getProject(env, next.child_project_id);
    if (existingChild) {
      root.series.status = existingChild.script?.status === "awaiting_approval" || existingChild.script?.status === "approved"
        ? "part_" + nextNumber + "_script_ready" : "part_" + nextNumber + "_script_in_progress";
      root.status = "series_part_transition";
      await saveProject(env, root);
      await setLatestProject(env, String(approvedProject.owner_user_id), existingChild.project_id);
      return { queued: true, existing: true, next_project_id: existingChild.project_id };
    }
  }
  let child = next.child_project_id ? await getProject(env, next.child_project_id) : null;
  if (!child) {
    child = createProjectManifest(root.topic + " — Part " + nextNumber);
    next.child_project_id = child.project_id;
  }
  next.status = "in_progress";
  next.script_status = "generating";
  next.started_at = new Date().toISOString();
  root.series.current_part = nextNumber;
  root.series.status = "part_" + nextNumber + "_script_generating";
  root.status = "series_part_transition";
  await saveProject(env, root);
  const ownerId = String(approvedProject.owner_user_id);
  const chatId = Number(callback?.message?.chat?.id || callback?.from?.id || 0);
  child.owner_user_id = ownerId;
  child.series_root_project_id = seriesId;
  child.series = JSON.parse(JSON.stringify(root.series));
  child.series.current_part = nextNumber;
  child.series.parts[nextNumber - 1] = { ...child.series.parts[nextNumber - 1], status: "in_progress", script_status: "generating" };
  const priorScript = String(approvedProject.files?.["scripts/narration.txt"] || "");
  const continuity = [
    "Previous approved part: " + partNumber,
    "Previous part ending (continue from this exact narrative state): " + priorScript.slice(-3200),
    "Established characters: " + JSON.stringify(approvedProject.production?.character_bible?.characters || []),
    "Series topic: " + String(root.topic || approvedProject.topic)
  ].join("\n");
  child.voice_profile = {
    provider: approvedProject.voice?.provider || "Gemini TTS",
    narrator_voice: approvedProject.voice?.voice || env.GEMINI_TTS_VOICE || "Kore"
  };
  child.production = {};
  for (const key of ["character_bible", "character_references", "animation_assets", "character_asset_generation"]) {
    if (approvedProject.production?.[key]) child.production[key] = approvedProject.production[key];
  }
  child.status = "series_script_generating";
  await saveProject(env, child);
  const minutes = Math.max(1, Number(approvedProject.script?.target_minutes || 7));
  const durationLabel = String(approvedProject.script?.target_duration || minutes);
  const language = String(approvedProject.script?.language || "Hindi");
  const requestId = crypto.randomUUID();
  try {
    const generated = await generateScript(env, root.topic + " — continuation of Part " + partNumber, language, minutes, durationLabel, null, {
      brief: "Create the next continuous installment of this connected story. This is Part " + nextNumber + " of " + total + ". Continue directly from the supplied continuity; do not restart, repeat the intro, or resolve the entire series prematurely. Preserve the existing cast and voice identities.",
      seriesPartNumber: nextNumber,
      partCount: total,
      seriesContinuityContext: continuity
    });
    await recordUsage(env, { request_id: requestId, user_id: ownerId, project_id: child.project_id, model: generated.usage.model, status: "success", ...generated.usage });
    const script = generated.script;
    child.script = {
      file: "scripts/narration.txt", language, target_minutes: minutes, target_duration: durationLabel,
      request_brief: "Connected series Part " + nextNumber + " of " + total,
      word_count: script.split(/\s+/).filter(Boolean).length,
      status: "awaiting_approval", usage: generated.usage, generation_request_id: requestId
    };
    child.files = { ...(child.files || {}), "scripts/narration.txt": script };
    child.status = "script_awaiting_approval";
    child.series.parts[nextNumber - 1] = { ...child.series.parts[nextNumber - 1], status: "in_progress", script_status: "awaiting_approval" };
    root.series.parts[nextNumber - 1] = { ...root.series.parts[nextNumber - 1], status: "in_progress", script_status: "awaiting_approval" };
    root.series.status = "part_" + nextNumber + "_script_ready";
    await saveProject(env, child);
    await saveProject(env, root);
    await setLatestProject(env, ownerId, child.project_id);
    await sendText(env, chatId,
      "🎬 SERIES PART " + nextNumber + "/" + total + " SCRIPT READY\nTopic: " + root.topic +
      "\nLanguage: " + language + "\nTarget: " + durationLabel + " minutes\nProject: " + child.project_id +
      "\n\n" + script,
      await keyboard(env, child.project_id)
    );
    return { queued: true, part_number: nextNumber, project_id: child.project_id };
  } catch (error) {
    next.status = "script_generation_failed";
    next.script_status = "failed";
    root.series.status = "part_" + nextNumber + "_script_failed";
    child.status = "script_generation_failed";
    child.last_production_error = { stage: "series_script_generation", message: String(error?.message || error).slice(0, 500), failed_at: new Date().toISOString() };
    await saveProject(env, child);
    await saveProject(env, root);
    throw error;
  }
}

export async function processTelegramUpdate(env, update) {
  if (update?.callback_query) await handleCallback(env, update.callback_query);
  else if (update?.message) await handleMessage(env, update);
}
export async function sendTelegramText(env, chatId, text) { return sendText(env, chatId, text); }
export async function updateTelegramProductionProgress(env, update, text) { return updateProductionProgress(env, update, text); }
