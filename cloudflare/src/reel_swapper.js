import { isAdmin } from "./access.js";
import { claimStudioProjectLock, releaseStudioProjectLock } from "./studio_project_lock.js";
import { enqueueStudioJob, startStudioJob, finishStudioJob } from "./studio_jobs.js";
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
  const swap=command(text)==="/reels"||command(caption)==="/reels"||command(caption)==="/swap"||hasVideo||Boolean(sourceUrl);
  if(!setcharacter&&!rigparts&&!setvoice&&!swap) return false;
  const chatId=Number(message?.chat?.id||0);
  if(!chatId||!isAdmin(env,String(userId||""))||((setcharacter||rigparts||setvoice)&&String(message?.chat?.type||"")!=="private")){if(chatId) await reply(env,chatId,"Reel Swapper आणि private character photo upload फक्त Admin च्या private chat मध्ये उपलब्ध आहे.");return true;}
  try{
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
        await reply(env,chatId,"🎬 UNTRACED REELS SETUP\nआता source video पाठव. Video मिळाल्यावर भाषा आणि duration निवडायला विचारेन.");
      }else await reply(env,chatId,"Video पाठव आणि caption मध्ये /reels लिही. त्यानंतर language आणि duration निवडता येईल.");
      return true;
    }
    if(!env.DB) throw new Error("D1 project storage is unavailable.");
    if(!env.DB) throw new Error("D1 project storage is unavailable.");
    const projectId=crypto.randomUUID();
    const lock=await claimStudioProjectLock(env.DB,"reels",projectId,userId);
    if(!lock.acquired){const active=lock.active||{};await reply(env,chatId,"⏳ UNTRACED GLOBAL STUDIO LOCK\\nAnother project is active.\\nType: "+String(active.project_type||"project")+"\\nNo second project was started.");return true;}
    const now=new Date().toISOString();
    try{
      const sourceFileId=state.file_id?String(state.file_id):"instagram:"+String(state.source_url||"");
      await env.DB.prepare("INSERT INTO reel_projects (project_id,user_id,chat_id,status,source_file_id,language,duration_seconds,created_at,updated_at) VALUES (?,?,?,'rendering',?,?,?,?,?)")
        .bind(projectId,userId,String(chatId),sourceFileId,state.lang,state.duration_seconds,now,now).run();
      await dispatchTrackedReel(env,projectId,userId,{mode:"reels",project_id:projectId,user_id:userId,file_id:String(state.file_id||""),source_url:String(state.source_url||""),chat_id:String(chatId),lang:state.lang,duration_seconds:state.duration_seconds});
      await reply(env,chatId,"🎬 UNTRACED REELS — project queue झाला.\\nSource: "+(media?"Telegram video":"Instagram URL")+"\\nAvailable source audio आणि duration (180 sec पर्यंत) ठेवण्याचा प्रयत्न होईल.\\n9:16 preview private Drive मध्ये save होईल; publishing आधी तुझी approval आवश्यक आहे.\\nProject: "+projectId);
    }catch(error){
      await env.DB.prepare("UPDATE reel_projects SET status='failed',error=?,updated_at=? WHERE project_id=? AND user_id=?").bind(String(error?.message||error).slice(0,500),new Date().toISOString(),projectId,userId).run();
      await releaseStudioProjectLock(env.DB,projectId);
      await reply(env,chatId,"🔴 Reel dispatch failed: "+String(error?.message||error).slice(0,300));
    }
    return true;
  }catch(error){await reply(env,chatId,"🔴 Reel Swapper dispatch failed: "+String(error?.message||error).slice(0,400));}
  return true;
}

export async function handleReelSetupCallback(env,callback){
  const data=String(callback?.data||"");
  if(!data.startsWith("reelsetup:")) return false;
  const userId=String(callback?.from?.id||"");
  const chatId=Number(callback?.message?.chat?.id||userId);
  const key="reel-swapper:setup:"+userId;
  if(!isAdmin(env,userId)){if(callback?.id) await fetch("https://api.telegram.org/bot"+env.TELEGRAM_BOT_TOKEN+"/answerCallbackQuery",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({callback_query_id:callback.id,text:"Admin only"})});return true;}
  const answer=async(text)=>{if(callback?.id) await fetch("https://api.telegram.org/bot"+env.TELEGRAM_BOT_TOKEN+"/answerCallbackQuery",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({callback_query_id:callback.id,text})});};
  const row=await env.DB.prepare("SELECT state_json,updated_at FROM telegram_wizard_states WHERE user_id=?").bind(key).first();
  let state=null;try{state=row?JSON.parse(row.state_json||"{}"):null;}catch{}
  if(!state||state.kind!=="reels"){await answer("Setup expired. Send /reels again.");return true;}
  const [,action,value]=data.split(":");
  if(action==="language"&&state.step==="language"&&["mr","hi","en"].includes(value)){
    state.lang=value;state.step="duration";
    await env.DB.prepare("UPDATE telegram_wizard_states SET state_json=?,updated_at=? WHERE user_id=?").bind(JSON.stringify(state),new Date().toISOString(),key).run();
    await answer("Language saved");
    await reply(env,chatId,"Language saved. 2/2 — Choose maximum output duration:",{inline_keyboard:[[
      {text:"15 sec",callback_data:"reelsetup:duration:15"},
      {text:"30 sec",callback_data:"reelsetup:duration:30"},
      {text:"60 sec",callback_data:"reelsetup:duration:60"}
    ]]});
    return true;
  }
  if(action==="duration"&&state.step==="duration"&&["15","30","60"].includes(value)){
    state.duration_seconds=Number(value);
    await env.DB.prepare("DELETE FROM telegram_wizard_states WHERE user_id=?").bind(key).run();
    await answer("Settings saved. Queueing Reel...");
    const projectId=crypto.randomUUID();
    const lock=await claimStudioProjectLock(env.DB,"reels",projectId,userId);
    if(!lock.acquired){const active=lock.active||{};await reply(env,chatId,"⏳ UNTRACED GLOBAL STUDIO LOCK\nAnother project is active.\nType: "+String(active.project_type||"project")+"\nProject: "+String(active.project_id||"unknown")+"\nNo second project was started.");return true;}
    const now=new Date().toISOString();
    try{
      await env.DB.prepare("INSERT INTO reel_projects (project_id,user_id,chat_id,status,source_file_id,language,duration_seconds,created_at,updated_at) VALUES (?,?,?,'rendering',?,?,?,?,?)")
        .bind(projectId,userId,String(chatId),String(state.file_id),state.lang,state.duration_seconds,now,now).run();
      await dispatchTrackedReel(env,projectId,userId,{mode:"reels",project_id:projectId,user_id:userId,file_id:String(state.file_id),source_url:String(state.source_url||""),chat_id:String(chatId),lang:state.lang,duration_seconds:state.duration_seconds});
      await reply(env,chatId,"🎬 UNTRACED REELS — project queue झाला.\nLanguage: "+state.lang+"\nMaximum duration: "+state.duration_seconds+" sec\nCPU render चालू आहे. Output private Google Drive मध्ये save होईल; Telegram ला review preview येईल. Publish तुझ्या approval शिवाय होणार नाही.\nProject: "+projectId);
    }catch(error){
      await env.DB.prepare("UPDATE reel_projects SET status='failed',error=?,updated_at=? WHERE project_id=? AND user_id=?").bind(String(error?.message||error).slice(0,500),new Date().toISOString(),projectId,userId).run();
      await releaseStudioProjectLock(env.DB,projectId);
      await reply(env,chatId,"🔴 Reel dispatch failed: "+String(error?.message||error).slice(0,300));
    }
    return true;
  }
  await answer("Choose the current setup step first.");
  return true;
}
