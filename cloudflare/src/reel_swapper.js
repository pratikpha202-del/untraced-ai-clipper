import { isAdmin } from "./access.js";

async function reply(env, chatId, text) {
  const response = await fetch("https://api.telegram.org/bot" + env.TELEGRAM_BOT_TOKEN + "/sendMessage", {
    method: "POST", headers: {"content-type":"application/json"},
    body: JSON.stringify({chat_id:chatId,text})
  });
  if (!response.ok) throw new Error("Telegram reply failed: " + response.status);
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
    body:JSON.stringify({ref,inputs})
  });
  if(!response.ok) throw new Error("GitHub Actions dispatch failed ("+response.status+"): "+(await response.text()).slice(0,300));
}

export async function handleReelSwapperUpdate(env,message,userId){
  const text=String(message?.text||"").trim();
  const caption=String(message?.caption||"").trim();
  const setvoice=text.split(/\s+/,1)[0].split("@",1)[0]==="/setvoice";
  const swap=caption.split(/\s+/,1)[0].split("@",1)[0]==="/swap";
  if(!setvoice&&!swap) return false;
  const chatId=Number(message?.chat?.id||0);
  if(!chatId||!isAdmin(env,String(userId||""))){if(chatId) await reply(env,chatId,"Reel Swapper हा Admin private chat साठीच उपलब्ध आहे.");return true;}
  try{
    if(setvoice){
      const source=message.reply_to_message;
      const media=source?.voice||source?.audio;
      if(!media){await reply(env,chatId,"15–30 सेकंदांचा voice note/audio पाठव आणि त्याला reply करून /setvoice लिही.");return true;}
      await dispatch(env,{mode:"setvoice",file_id:String(media.file_id),chat_id:String(chatId),dress:"default",lang:"mr",custom_text:""});
      await reply(env,chatId,"🎙️ Voice sample private R2 storage मध्ये save करण्यासाठी queue झाला. GitHub मध्ये sample commit होणार नाही.");
      return true;
    }
    const media=message.video||(message.document&&String(message.document.mime_type||"").startsWith("video/")?message.document:null);
    if(!media){await reply(env,chatId,"Video पाठव आणि caption मध्ये /swap dress=default lang=mr लिही.");return true;}
    const get=(key,def)=>{const m=caption.match(new RegExp("(?:^|\\s)"+key+"=([^\\s]+)"));return m?m[1]:def;};
    const custom=caption.match(/(?:^|\s)text=(.+)$/s);
    const dress=get("dress","default").replace(/[^a-zA-Z0-9_-]/g,"").slice(0,40)||"default";
    const lang=get("lang","mr").toLowerCase();
    if(!["mr","hi","en"].includes(lang)){await reply(env,chatId,"lang फक्त mr, hi किंवा en असू शकते.");return true;}
    await dispatch(env,{mode:"swap",file_id:String(media.file_id),chat_id:String(chatId),dress,lang,custom_text:custom?custom[1].slice(0,4000):""});
    await reply(env,chatId,"⚙️ Reel queue झाला. CPU-only pose/segmentation आणि UNTRACED 2D renderer चालू झाल्यावर output इथे पाठवला जाईल.");
  }catch(error){await reply(env,chatId,"🔴 Reel Swapper dispatch failed: "+String(error?.message||error).slice(0,400));}
  return true;
}
