import { isAdmin } from "./access.js";
import { claimStudioProjectLock, releaseStudioProjectLock } from "./studio_project_lock.js";
import { enqueueStudioJob, startStudioJob, finishStudioJob } from "./studio_jobs.js";
import { generateReelScript } from "./reel_creator.js";
import { createProjectManifest } from "./logic.js";
import { recordUsage } from "./usage.js";
import { listPrivateDriveCharacterAssetInventory, uploadPrivateDriveCharacterAsset, uploadPrivateDriveVoiceReference } from "./youtube_publishing.js";

export function summarizeCharacterAssetInventory(files, characterId = "CHAR_PRATIK") {
  const token = String(characterId || "").toUpperCase();
  const owned = (Array.isArray(files) ? files : []).filter((file) => {
    const props = file?.appProperties || {};
    return String(props.untraced_character_id || "").toUpperCase() === token ||
      String(file?.name || "").toUpperCase().includes("_" + token + "_");
  });
  const references = owned.filter((file) => {
    const props = file.appProperties || {};
    return ["reference", "reference_preview"].includes(String(props.untraced_asset_type || "")) ||
      /master.*reference|reference.*char_pratik/i.test(String(file.name || ""));
  });
  const manifests = owned.filter((file) =>
    String(file.appProperties?.untraced_asset_type || "") === "manifest" ||
    /manifest/i.test(String(file.name || ""))
  );
  const partFiles = owned.filter((file) =>
    String(file.appProperties?.untraced_asset_type || "") === "rig_part" ||
    /_rig_part_/i.test(String(file.name || ""))
  );
  const byName = new Map();
  for (const file of partFiles) {
    const props = file.appProperties || {};
    const name = String(props.untraced_asset_name || String(file.name || "").replace(/^.*_rig_part_/i, "").replace(/\\.[^.]+$/, "") || "unnamed");
    if (!byName.has(name)) byName.set(name, []);
    byName.get(name).push(file);
  }
  return {
    referenceCount: references.length,
    manifestCount: manifests.length,
    rigPartFileCount: partFiles.length,
    uniqueRigPartCount: byName.size,
    rigParts: [...byName.entries()].map(([name, matches]) => ({ name, count: matches.length, files: matches.map((file) => String(file.name || "unnamed file")) })),
    duplicatePartNames: [...byName.entries()].filter(([, matches]) => matches.length > 1).map(([name]) => name),
    matchedFileCount: owned.length
  };
}

async function reply(env, chatId, text, reply_markup) {
  const response = await fetch("https://api.telegram.org/bot" + env.TELEGRAM_BOT_TOKEN + "/sendMessage", {
    method: "POST", headers: {"content-type":"application/json"},
    body: JSON.stringify({chat_id:chatId,text,...(reply_markup?{reply_markup}:{})})
  });
  if (!response.ok) throw new Error("Telegram reply failed: " + response.status);
}


function reelCreatorSceneCount(durationSeconds) {
  return Math.max(3, Math.min(8, Math.ceil(Number(durationSeconds || 30) / 8)));
}

function reelCreatorReviewKeyboard(ref) {
  return { inline_keyboard: [[
    { text: "Approve script", callback_data: "approve:" + ref },
    { text: "Regenerate", callback_data: "regen:" + ref },
    { text: "Reject", callback_data: "reject:" + ref }
  ]] };
}

async function createReelCreatorDraft(env, chatId, userId, state, existingProject = null) {
  const mode = state.mode === "script" ? "script" : "topic";
  const topic = String(state.topic || (state.source_script || "").split("\n")[0] || "Short-form Reel").slice(0, 180);
  const requestId = crypto.randomUUID();
  const languageName = ({ mr: "Marathi", hi: "Hindi", en: "English" })[String(state.lang || "").toLowerCase()] || String(state.lang || "Marathi");
  let generated;
  try {
    generated = await generateReelScript(env, {
      mode, topic, sourceScript: state.source_script || "",
      language: languageName, durationSeconds: Number(state.duration_seconds || 30)
    });
    await recordUsage(env, {
      request_id: requestId, user_id: userId, project_id: existingProject?.project_id || null,
      model: generated.provider, status: "success", ...(generated.usage || {})
    });
  } catch (error) {
    await recordUsage(env, {
      request_id: requestId, user_id: userId, project_id: existingProject?.project_id || null,
      model: error?.provider || "provider_rotation", status: "failed",
      ...(error?.usage || {}), error_code: error?.httpStatus || "reel_script_generation_error"
    });
    throw error;
  }

  const now = new Date().toISOString();
  const project = existingProject || createProjectManifest(topic);
  const durationSeconds = Math.max(15, Math.min(60, Number(state.duration_seconds || 30)));
  const sceneCount = reelCreatorSceneCount(durationSeconds);
  project.owner_user_id = String(userId);
  project.topic = topic;
  project.content_mode = "reel_creator";
  project.output_profile = {
    kind: "vertical_reel", aspect_ratio: "9:16", target: "instagram_reels",
    required_aspects: ["9:16"], derived_short_outputs: false
  };
  project.status = "script_awaiting_approval";
  project.created_at = project.created_at || now;
  project.updated_at = now;
  project.script = {
    file: "scripts/narration.txt", language: languageName,
    target_minutes: durationSeconds / 60, target_duration: durationSeconds + " seconds",
    request_brief: mode === "script" ? "Adapt supplied script into a short vertical Reel." : "Create a short vertical Reel from the supplied topic.",
    request_interpreted_automatically: true,
    word_count: generated.wordCount, status: "awaiting_approval",
    generation_request_id: requestId, version: "reel-" + crypto.randomUUID(),
    revision: Math.max(1, Number(existingProject?.script?.revision || 0) + 1),
    replaced_version: existingProject?.script?.version || null,
    generated_at: now, usage: generated.usage || {}, mode
  };
  project.files = { "scripts/narration.txt": generated.script };
  project.series = { enabled: false, total_parts: 1, current_part: 1 };
  project.reel_creator = {
    mode, source_script: mode === "script" ? String(state.source_script || "") : "",
    duration_seconds: durationSeconds, language_code: String(state.lang || "mr"), status: "script_awaiting_approval"
  };
  project.scenes = (Array.isArray(project.scenes) ? project.scenes : []).slice(0, sceneCount).map((scene, index) => ({
    ...scene, scene: index + 1, filename: "scene_" + String(index + 1).padStart(3, "0") + ".png",
    prompt: "Create a cinematic 2D illustrated vertical 9:16 scene for this short Reel: " + topic +
      ". Scene " + (index + 1) + " of " + sceneCount + ". Keep consistent characters and visual style, no text or logos.",
    status: "pending"
  }));
  project.production = {
    target_scene_count: sceneCount,
    image_generation_mode: "full_scene",
    scene_status: "pending",
    scenes: [],
    character_bible: null,
    character_references: {},
    character_assets: {},
    animation_auto_authoring: { enabled: true, engine: "own_2d" }
  };
  project.fixed_providers = {
    images: "Cloudflare Workers AI",
    voice: "Google AI Studio / Gemini TTS API"
  };
  project.render = null;
  project.images = {};
  project.audio = {};
  project.voice = {};

  if (!existingProject) {
    const lock = await claimStudioProjectLock(env.DB, "reels", project.project_id, userId);
    if (!lock.acquired) throw new Error("This Reel project is already active.");
  }
  try {
    const saved = await env.DB.prepare(
      "INSERT INTO projects (project_id, user_id, topic, status, created_at, updated_at, project_json) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(project_id) DO UPDATE SET status = excluded.status, topic = excluded.topic, updated_at = excluded.updated_at, project_json = excluded.project_json WHERE user_id = excluded.user_id"
    ).bind(project.project_id, String(userId), topic, project.status, project.created_at, now, JSON.stringify(project)).run();
    if (saved?.success === false) throw new Error("Could not save the Reel Creator project.");
  } catch (error) {
    if (!existingProject) await releaseStudioProjectLock(env.DB, project.project_id);
    throw error;
  }
  if (existingProject) {
    await env.DB.prepare("DELETE FROM callback_refs WHERE project_id = ?").bind(project.project_id).run();
  }
  const ref = crypto.randomUUID().replaceAll("-", "").slice(0, 16);
  await env.DB.prepare("INSERT OR REPLACE INTO callback_refs (ref, project_id, created_at) VALUES (?, ?, ?)")
    .bind(ref, project.project_id, now).run();
  await reply(env, chatId,
    "🎬 REEL SCRIPT READY\nMode: " + mode.toUpperCase() +
    "\nTopic: " + topic + "\nLanguage: " + project.script.language +
    "\nDuration: " + durationSeconds + " seconds\nWords: " + generated.wordCount +
    "\nProject: " + project.project_id + "\n\n" + generated.script,
    reelCreatorReviewKeyboard(ref)
  );
  return project;
}

export async function regenerateReelCreatorScript(env, chatId, userId, project) {
  const state = {
    mode: project.reel_creator?.mode || "topic",
    topic: project.topic,
    source_script: project.reel_creator?.source_script || "",
    lang: project.script?.language || "Marathi",
    duration_seconds: Number(project.reel_creator?.duration_seconds || Math.round(Number(project.script?.target_minutes || 0.5) * 60))
  };
  return createReelCreatorDraft(env, chatId, userId, state, project);
}

async function dispatchTrackedReel(env, projectId, userId, inputs) {
  const job = await enqueueStudioJob(env.DB, {
    projectId, ownerUserId: String(userId), studioType: "reels", stage: "source_video_repurpose",
    idempotencyKey: String(projectId) + ":source_video_repurpose:r1",
    payload: { source_url: inputs.source_url || "", file_id: inputs.file_id || "",
      language: inputs.lang || "mr", duration_seconds: Number(inputs.duration_seconds || 180) }
  });
  if (!job.created && ["queued", "running", "succeeded"].includes(String(job.job.status))) {
    throw new Error("This Reel source job is already registered as " + job.job.status + ".");
  }
  const workerId = "github-actions:reels:" + String(projectId);
  const started = await startStudioJob(env.DB, job.job.job_id, workerId, 5400);
  if (!started) throw new Error("Reel source job could not acquire its worker lease.");
  try {
    await dispatch(env, inputs);
  } catch (error) {
    await finishStudioJob(env.DB, job.job.job_id, workerId, "failed", {
      errorCode: "reel_dispatch_failed", error: String(error?.message || error).slice(0, 500)
    });
    throw error;
  }
  return job.job.job_id;
}

async function dispatch(env, inputs) {
  const token=String(env.GITHUB_ACTIONS_TOKEN||"");
  if(!token) throw new Error("Worker secret GITHUB_ACTIONS_TOKEN is missing (Actions: write required).");
  const repo=String(env.GITHUB_REPOSITORY||"pratikpha202-del/untraced-ai-clipper");
  const ref=String(env.GITHUB_WORKFLOW_REF||"main");
  const response=await fetch("https://api.github.com/repos/"+repo+"/actions/workflows/reel_swapper.yml/dispatches",{
    method:"POST",
    headers:{accept:"application/vnd.github+json",authorization:"Bearer "+token,
      "x-github-api-version":"2022-11-28","content-type":"application/json","user-agent":"UNTRACED-Cloudflare-Worker"},
    body:JSON.stringify({ref,inputs:inputs.mode==="reels"?{project_id:inputs.project_id,user_id:inputs.user_id,chat_id:inputs.chat_id,file_id:inputs.file_id||"",source_url:inputs.source_url||"",lang:inputs.lang||"mr",duration_seconds:String(inputs.duration_seconds||180)}:inputs})
  });
  if(!response.ok) throw new Error("GitHub Actions dispatch failed ("+response.status+"): "+(await response.text()).slice(0,300));
}

export async function handleReelSwapperUpdate(env,message,userId){
  const text=String(message?.text||"").trim();
  const caption=String(message?.caption||"").trim();
  const command=(value)=>String(value||"").trim().split(" ",1)[0].split("@",1)[0];
  const pendingKey="reel-swapper:char:"+String(userId||"");
  const voiceKey="reel-swapper:voice:"+String(userId||"");
  const setupKey="reel-swapper:setup:"+String(userId||"");
  const setupRow=env.DB ? await env.DB.prepare("SELECT state_json, updated_at FROM telegram_wizard_states WHERE user_id = ?").bind(setupKey).first() : null;
  let setupState=null;
  if(setupRow){const age=Date.now()-Date.parse(String(setupRow.updated_at||""));if(Number.isFinite(age)&&age>=0&&age<=30*60*1000){try{setupState=JSON.parse(setupRow.state_json||"{}");}catch{}}else await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id = ?").bind(setupKey).run();}
  const pendingRow=env.DB ? await env.DB.prepare("SELECT state_json, updated_at FROM telegram_wizard_states WHERE user_id = ?").bind(pendingKey).first() : null;
  const pendingVoiceRow=env.DB ? await env.DB.prepare("SELECT state_json, updated_at FROM telegram_wizard_states WHERE user_id = ?").bind(voiceKey).first() : null;
  let pendingVoice=false;
  if(pendingVoiceRow){
    const age=Date.now()-Date.parse(String(pendingVoiceRow.updated_at||""));
    if(Number.isFinite(age)&&age>=0&&age<=30*60*1000){try{pendingVoice=JSON.parse(pendingVoiceRow.state_json||"{}").step==="awaiting_owner_voice_wav";}catch{}}
    else await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id = ?").bind(voiceKey).run();
  }
  let pendingCharacterPhoto=false;
  if(pendingRow){
    const age=Date.now()-Date.parse(String(pendingRow.updated_at||""));
    if(Number.isFinite(age)&&age>=0&&age<=30*60*1000){
      try{pendingCharacterPhoto=JSON.parse(pendingRow.state_json||"{}").step==="awaiting_char_pratik_photo";}catch{}
    }else{
      await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id = ?").bind(pendingKey).run();
    }
  }
  const hasImage=Boolean(message?.photo?.length||(message?.document&&String(message.document.mime_type||"").startsWith("image/")));
  const setcharacter=command(text)==="/setcharacter"||command(caption)==="/setcharacter"||(pendingCharacterPhoto&&hasImage);
  const rigparts=command(text)==="/rigparts";
  const hasAudio=Boolean(message?.audio||message?.voice||(message?.document&&String(message.document.mime_type||"").startsWith("audio/")));
  const setvoice=command(text)==="/setvoice"||command(caption)==="/setvoice"||(pendingVoice&&hasAudio);
  const hasVideo=Boolean(message?.video||(message?.document&&String(message.document.mime_type||"").startsWith("video/")));
  const candidateText=[text,caption].filter(Boolean).join("\n");
  const instagramMatch=candidateText.match(/https?:\/\/(?:www\.)?instagram\.com\/(?:reel|reels|p|tv|share\/reel)\/[A-Za-z0-9_-]+\/?(?:\?[^\s]*)?/i);
  const sourceUrl=instagramMatch?instagramMatch[0].replace(/[),.!?]+$/,""):"";
  const creatorPending=setupState?.kind==="reel_creator";
  const swap=command(text)==="/reels"||command(caption)==="/reels"||command(caption)==="/swap"||hasVideo||Boolean(sourceUrl)||creatorPending;
  if(!setcharacter&&!rigparts&&!setvoice&&!swap) return false;
  const chatId=Number(message?.chat?.id||0);
  if(!chatId||!isAdmin(env,String(userId||""))||((setcharacter||rigparts||setvoice)&&String(message?.chat?.type||"")!=="private")){if(chatId) await reply(env,chatId,"Reel Swapper आणि private character photo upload फक्त Admin च्या private chat मध्ये उपलब्ध आहे.");return true;}
  try{
    if(creatorPending){
      if(command(text)==="/cancel"){
        await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id = ?").bind(setupKey).run();
        await reply(env,chatId,"Reel Creator setup cancelled. No project was created.");
        return true;
      }
      if(setupState.step==="awaiting_topic"||setupState.step==="awaiting_script"){
        const input=String(text||"").trim();
        if(!input){
          await reply(env,chatId,setupState.step==="awaiting_topic"?"Send a topic as text.":"Paste your script as text.");
          return true;
        }
        if(setupState.step==="awaiting_topic") setupState.topic=input.slice(0,500);
        else {
          setupState.source_script=input.slice(0,12000);
          setupState.topic=input.split("\n")[0].slice(0,180)||"Script-based Reel";
        }
        setupState.step="language";
        await env.DB.prepare("UPDATE telegram_wizard_states SET state_json=?,updated_at=? WHERE user_id=?")
          .bind(JSON.stringify(setupState),new Date().toISOString(),setupKey).run();
        await reply(env,chatId,"Choose the Reel language:",{inline_keyboard:[[
          {text:"मराठी",callback_data:"reelcreate:language:mr"},
          {text:"हिंदी",callback_data:"reelcreate:language:hi"},
          {text:"English",callback_data:"reelcreate:language:en"}
        ]]});
        return true;
      }
      await reply(env,chatId,"Finish the current Reel Creator setup using the buttons above, or send /cancel.");
      return true;
    }
    if(rigparts){
      const files=await listPrivateDriveCharacterAssetInventory(env,String(userId));
      const inventory=summarizeCharacterAssetInventory(files,"CHAR_PRATIK");
      const lines=[
        "🔎 CHAR_PRATIK — Private Drive inventory",
        "Master/reference files: "+inventory.referenceCount,
        "Rig part files: "+inventory.rigPartFileCount,
        "Unique rig parts: "+inventory.uniqueRigPartCount+"/16",
        "Manifest files: "+inventory.manifestCount,
        "",
        inventory.rigParts.length ? "Rig parts found:" : "Rig parts: none identified."
      ];
      for(const part of inventory.rigParts) lines.push("• "+part.name+(part.count>1?" (duplicate files: "+part.count+")":""));
      if(inventory.duplicatePartNames.length) lines.push("", "⚠️ Duplicate part labels: "+inventory.duplicatePartNames.join(", "));
      lines.push("", "ही फक्त inventory तपासणी आहे. कोणतीही file बदललेली, delete किंवा generate केलेली नाही.");
      await reply(env,chatId,lines.join("\n").slice(0,3900));
      return true;
    }
    if(setcharacter){
      const source=hasImage ? message : (message.reply_to_message||null);
      const photo=source?.photo;
      const document=source?.document;
      const media=photo?.length ? photo[photo.length-1] :
        (document&&String(document.mime_type||"").startsWith("image/") ? document : null);
      if(!media){
        if(command(text)==="/setcharacter"&&!message.reply_to_message){
          if(!env.DB) throw new Error("Photo request state storage (D1) is unavailable.");
          await env.DB.prepare("INSERT INTO telegram_wizard_states (user_id, state_json, updated_at) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at")
            .bind(pendingKey,JSON.stringify({step:"awaiting_char_pratik_photo",chat_id:chatId}),new Date().toISOString()).run();
          await reply(env,chatId,"📸 CHAR_PRATIK साठी तुझा स्पष्ट फोटो आता पाठव. फोटोसोबत caption किंवा command देण्याची गरज नाही.\nफोटो मिळाल्यावर तो private Google Drive मधील CHAR_PRATIK folder मध्ये save करेन.\nGoogle Drive आधी /connectdrive ने connect असणे आवश्यक आहे. हा photo request 30 मिनिटे active राहील.");
        }else{
          await reply(env,chatId,"📸 तुझा फोटो पाठव आणि caption मध्ये /setcharacter लिही. किंवा फोटोला reply करून /setcharacter पाठव. Google Drive आधी /connectdrive ने connect असणे आवश्यक आहे.");
        }
        return true;
      }
      const fileInfoResponse=await fetch("https://api.telegram.org/bot"+env.TELEGRAM_BOT_TOKEN+"/getFile?file_id="+encodeURIComponent(String(media.file_id)));
      const fileInfo=await fileInfoResponse.json().catch(()=>({}));
      if(!fileInfoResponse.ok||!fileInfo.ok||!fileInfo.result?.file_path) throw new Error("Telegram फोटो डाउनलोड करता आला नाही.");
      if(Number(fileInfo.result.file_size||0)>15*1024*1024) throw new Error("फोटो 15 MB पेक्षा मोठा आहे. कृपया कमी आकाराचा फोटो पाठव.");
      const mimeType=String(document?.mime_type|| (String(fileInfo.result.file_path).toLowerCase().endsWith(".png")?"image/png":"image/jpeg"));
      if(!["image/jpeg","image/png","image/webp"].includes(mimeType)) throw new Error("फोटो JPG, PNG किंवा WEBP स्वरूपात पाठव.");
      const imageResponse=await fetch("https://api.telegram.org/file/bot"+env.TELEGRAM_BOT_TOKEN+"/"+fileInfo.result.file_path);
      if(!imageResponse.ok) throw new Error("Telegram फोटो डाउनलोड अयशस्वी.");
      const bytes=new Uint8Array(await imageResponse.arrayBuffer());
      if(!bytes.byteLength||bytes.byteLength>15*1024*1024) throw new Error("फोटो रिकामा आहे किंवा 15 MB मर्यादेपेक्षा मोठा आहे.");
      const saved=await uploadPrivateDriveCharacterAsset(env,String(userId),"reel-swapper-master","CHAR_PRATIK","reference","portrait",bytes,mimeType);
      if(env.DB) await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id = ?").bind(pendingKey).run();
      await reply(env,chatId,"✅ CHAR_PRATIK चा master reference तुझ्या private Google Drive मध्ये सेव्ह झाला.\nDrive file: "+saved.drive_file_name+"\nआता याच फोटोवरून rig तयार होईल. आधीचे rig parts/backgrounds overwrite केलेले नाहीत.\nटीप: 16/16 rig generation अजून चालवलेले नाही.");
      return true;
    }
    if(setvoice){
      const source=hasAudio ? message : (message.reply_to_message||null);
      const media=source?.audio||source?.voice||(source?.document&&String(source.document.mime_type||"").startsWith("audio/")?source.document:null);
      if(!media){
        if(!env.DB) throw new Error("Voice request state storage (D1) is unavailable.");
        await env.DB.prepare("INSERT INTO telegram_wizard_states (user_id,state_json,updated_at) VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json,updated_at=excluded.updated_at")
          .bind(voiceKey,JSON.stringify({step:"awaiting_owner_voice_wav",chat_id:chatId}),new Date().toISOString()).run();
        await reply(env,chatId,"🎙️ तुझ्या आवाजाचा WAV audio file इथे पाठव. कृपया Telegram मध्ये File/Document म्हणून WAV पाठव (voice-note/OGG किंवा MP3 नको).\nमी तो थेट private Google Drive मध्ये UNTRACED_voice_reference_90s.wav नावाने save करून verify करेन. हा request 30 मिनिटे active राहील.");
        return true;
      }
      const fileInfoResponse=await fetch("https://api.telegram.org/bot"+env.TELEGRAM_BOT_TOKEN+"/getFile?file_id="+encodeURIComponent(String(media.file_id)));
      const fileInfo=await fileInfoResponse.json().catch(()=>({}));
      if(!fileInfoResponse.ok||!fileInfo.ok||!fileInfo.result?.file_path) throw new Error("Telegram audio file माहिती मिळाली नाही.");
      if(Number(fileInfo.result.file_size||media.file_size||0)>20*1024*1024) throw new Error("Voice reference 20 MB पेक्षा मोठी आहे.");
      if(!String(fileInfo.result.file_path).toLowerCase().endsWith(".wav")) throw new Error("कृपया WAV audio file Document म्हणून पाठव. Telegram voice note/OGG किंवा MP3 चालणार नाही.");
      const audioResponse=await fetch("https://api.telegram.org/file/bot"+env.TELEGRAM_BOT_TOKEN+"/"+fileInfo.result.file_path);
      if(!audioResponse.ok) throw new Error("Telegram वरून voice audio download अयशस्वी.");
      const bytes=new Uint8Array(await audioResponse.arrayBuffer());
      const saved=await uploadPrivateDriveVoiceReference(env,String(userId),bytes);
      if(env.DB) await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id = ?").bind(voiceKey).run();
      await reply(env,chatId,"✅ तुझा voice reference private Google Drive मध्ये save आणि verify झाला.\nFile: "+saved.drive_file_name+"\nSize: "+saved.size_bytes+" bytes\nआता पुढच्या narration render मध्ये हाच voice reference वापरता येईल. प्रत्येक scene साठी वेगळा voice sample पुन्हा मागितला जाणार नाही.");
      return true;
    }
    const media=message.video||(message.document&&String(message.document.mime_type||"").startsWith("video/")?message.document:null);
    if(media||sourceUrl){
      if(!env.DB) throw new Error("D1 project setup storage is unavailable.");
      const state=setupState?.kind==="reels"?{...setupState}:{kind:"reels",chat_id:chatId};
      state.file_id=media?String(media.file_id):"";
      state.source_url=media?"":sourceUrl;
      state.step="language";
      await env.DB.prepare("INSERT INTO telegram_wizard_states (user_id,state_json,updated_at) VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json,updated_at=excluded.updated_at")
        .bind(setupKey,JSON.stringify(state),new Date().toISOString()).run();
      await reply(env,chatId,"🎬 REELS SOURCE RECEIVED\\n1/2 — Choose the source language:",{inline_keyboard:[[
        {text:"मराठी",callback_data:"reelsetup:language:mr"},
        {text:"हिंदी",callback_data:"reelsetup:language:hi"},
        {text:"English",callback_data:"reelsetup:language:en"}
      ]]});
      return true;
    }
    if(!media&&!sourceUrl){
      if(command(text)==="/reels"){
        if(!env.DB) throw new Error("D1 project setup storage is unavailable.");
        const state={kind:"reels",step:"awaiting_video",chat_id:chatId};
        await env.DB.prepare("INSERT INTO telegram_wizard_states (user_id,state_json,updated_at) VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json,updated_at=excluded.updated_at")
          .bind(setupKey,JSON.stringify(state),new Date().toISOString()).run();
        await reply(env,chatId,"🎬 UNTRACED REELS STUDIO\nChoose how to create your Reel:",{inline_keyboard:[
          [{text:"Topic → Reel",callback_data:"reelmode:topic"},{text:"Script → Reel",callback_data:"reelmode:script"}],
          [{text:"Source Video → Reel",callback_data:"reelmode:source"}]
        ]});
      }else await reply(env,chatId,"Video पाठव आणि caption मध्ये /reels लिही. त्यानंतर language आणि duration निवडता येईल.");
      return true;
    }
  }catch(error){await reply(env,chatId,"🔴 Reel Swapper dispatch failed: "+String(error?.message||error).slice(0,400));}
  return true;
}

export async function handleReelSetupCallback(env, callback) {
  const data = String(callback?.data || "");
  if (!["reelsetup:", "reelmode:", "reelcreate:"].some((prefix) => data.startsWith(prefix))) return false;
  const userId = String(callback?.from?.id || "");
  const chatId = Number(callback?.message?.chat?.id || userId);
  const key = "reel-swapper:setup:" + userId;
  if (!isAdmin(env, userId)) {
    if (callback?.id) await fetch("https://api.telegram.org/bot" + env.TELEGRAM_BOT_TOKEN + "/answerCallbackQuery", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ callback_query_id: callback.id, text: "Admin only" })
    });
    return true;
  }
  const answer = async (text) => {
    if (callback?.id) await fetch("https://api.telegram.org/bot" + env.TELEGRAM_BOT_TOKEN + "/answerCallbackQuery", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ callback_query_id: callback.id, text })
    });
  };
  const row = await env.DB.prepare("SELECT state_json,updated_at FROM telegram_wizard_states WHERE user_id=?").bind(key).first();
  let state = null;
  try { state = row ? JSON.parse(row.state_json || "{}") : null; } catch {}

  if (data.startsWith("reelmode:")) {
    const mode = data.split(":")[1];
    if (mode === "source") {
      state = { kind: "reels", step: "awaiting_video", chat_id: chatId };
      await env.DB.prepare("INSERT INTO telegram_wizard_states (user_id,state_json,updated_at) VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json,updated_at=excluded.updated_at")
        .bind(key, JSON.stringify(state), new Date().toISOString()).run();
      await answer("Source-video mode selected");
      await reply(env, chatId, "🎬 SOURCE VIDEO TO REEL\nSend an Instagram Reel URL or Telegram video. I will ask language and duration before rendering.");
      return true;
    }
    if (mode === "topic" || mode === "script") {
      state = { kind: "reel_creator", mode, step: mode === "topic" ? "awaiting_topic" : "awaiting_script", chat_id: chatId };
      await env.DB.prepare("INSERT INTO telegram_wizard_states (user_id,state_json,updated_at) VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET state_json=excluded.state_json,updated_at=excluded.updated_at")
        .bind(key, JSON.stringify(state), new Date().toISOString()).run();
      await answer(mode === "topic" ? "Topic-to-Reel selected" : "Script-to-Reel selected");
      await reply(env, chatId, mode === "topic"
        ? "📝 TOPIC TO REEL\nSend one topic. I will write a hook-first short script for your approval."
        : "📝 SCRIPT TO REEL\nPaste your script. I will adapt it to a 15, 30 or 60 second Reel for your approval.");
      return true;
    }
    await answer("Unknown Reel mode");
    return true;
  }

  const isCreator = data.startsWith("reelcreate:");
  const prefix = isCreator ? "reelcreate:" : "reelsetup:";
  const [, action, value] = data.split(":");
  if (!state || (isCreator ? state.kind !== "reel_creator" : state.kind !== "reels")) {
    await answer("Setup expired. Send /reels again.");
    return true;
  }

  if (action === "language" && state.step === "language" && ["mr", "hi", "en"].includes(value)) {
    state.lang = value;
    state.step = "duration";
    await env.DB.prepare("UPDATE telegram_wizard_states SET state_json=?,updated_at=? WHERE user_id=?")
      .bind(JSON.stringify(state), new Date().toISOString(), key).run();
    await answer("Language saved");
    await reply(env, chatId, "Language saved. Choose maximum output duration:", { inline_keyboard: [[
      { text: "15 sec", callback_data: prefix + "duration:15" },
      { text: "30 sec", callback_data: prefix + "duration:30" },
      { text: "60 sec", callback_data: prefix + "duration:60" }
    ]] });
    return true;
  }

  if (action === "duration" && state.step === "duration" && ["15", "30", "60"].includes(value)) {
    state.duration_seconds = Number(value);
    await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id=?").bind(key).run();
    await answer("Settings saved");
    if (isCreator) {
      try {
        const project = await createReelCreatorDraft(env, chatId, userId, state);
        await reply(env, chatId, "✅ Reel script project created. Approve the script above to start vertical production.\nProject: " + project.project_id);
      } catch (error) {
        await reply(env, chatId, "🔴 Reel script generation failed: " + String(error?.message || error).slice(0, 300));
      }
      return true;
    }

    const projectId = crypto.randomUUID();
    const lock = await claimStudioProjectLock(env.DB, "reels", projectId, userId);
    if (!lock.acquired) {
      await reply(env, chatId, "⏳ UNTRACED PROJECT LOCK\nThis Reel project could not acquire its own project lock. No duplicate project was started.");
      return true;
    }
    const now = new Date().toISOString();
    try {
      const sourceFileId = state.file_id ? String(state.file_id) : "instagram:" + String(state.source_url || "");
      await env.DB.prepare("INSERT INTO reel_projects (project_id,user_id,chat_id,status,source_file_id,language,duration_seconds,created_at,updated_at) VALUES (?,?,?,'rendering',?,?,?,?,?)")
        .bind(projectId, userId, String(chatId), sourceFileId, state.lang, state.duration_seconds, now, now).run();
      await dispatchTrackedReel(env, projectId, userId, {
        mode: "reels", project_id: projectId, user_id: userId,
        file_id: String(state.file_id || ""), source_url: String(state.source_url || ""),
        chat_id: String(chatId), lang: state.lang, duration_seconds: state.duration_seconds
      });
      await reply(env, chatId, "🎬 UNTRACED SOURCE REEL — project queued.\nLanguage: " + state.lang +
        "\nMaximum duration: " + state.duration_seconds + " sec\nSource-video repurposing is running. Output will be saved privately to Google Drive; Telegram will receive a review preview. Nothing is published without approval.\nProject: " + projectId);
    } catch (error) {
      await env.DB.prepare("UPDATE reel_projects SET status='failed',error=?,updated_at=? WHERE project_id=? AND user_id=?")
        .bind(String(error?.message || error).slice(0, 500), new Date().toISOString(), projectId, userId).run();
      await releaseStudioProjectLock(env.DB, projectId);
      await reply(env, chatId, "🔴 Reel dispatch failed: " + String(error?.message || error).slice(0, 300));
    }
    return true;
  }
  await answer("Choose the current setup step first.");
  return true;
}
