"""Telegram entrypoint for private-R2 CPU reel processing."""
from __future__ import annotations
import os,subprocess,requests
from pathlib import Path
from .r2_storage import get_private,get_private_optional,put_private,rig_key
from .voice_cloner import make_voice
from .background_cleanup import make_clean_plate
from .engine_adapter import render

TOKEN=os.environ["TELEGRAM_BOT_TOKEN"];API=f"https://api.telegram.org/bot{TOKEN}";FILE=f"https://api.telegram.org/file/bot{TOKEN}"
WORK=Path("reels_swapper/.work");WORK.mkdir(parents=True,exist_ok=True)

def tg_file(file_id,target):
    r=requests.get(API+"/getFile",params={"file_id":file_id},timeout=45);r.raise_for_status();body=r.json()
    if not body.get("ok"): raise RuntimeError("Telegram getFile failed")
    data=requests.get(FILE+"/"+body["result"]["file_path"],timeout=180);data.raise_for_status()
    target.write_bytes(data.content)
    if not target.stat().st_size: raise RuntimeError("Telegram file was empty")

def send_text(chat,text):
    r=requests.post(API+"/sendMessage",json={"chat_id":chat,"text":text},timeout=45);r.raise_for_status()

def send_video(chat,path,caption):
    with open(path,"rb") as handle:
        r=requests.post(API+"/sendVideo",data={"chat_id":chat,"caption":caption[:900]},
          files={"video":("untraced_reel.mp4",handle,"video/mp4")},timeout=300)
    if not r.ok: raise RuntimeError("Telegram sendVideo failed: "+r.text[:300])

def main():
    mode=os.environ.get("INPUT_MODE","swap").strip();file_id=os.environ["INPUT_FILE_ID"];chat=os.environ["INPUT_CHAT_ID"]
    if mode=="setvoice":
        raw=WORK/"voice_source.ogg";wav=WORK/"pratik_sample.wav";tg_file(file_id,raw)
        subprocess.run(["ffmpeg","-y","-i",str(raw),"-ar","22050","-ac","1",str(wav)],check=True,capture_output=True)
        put_private(wav,f"reels-swapper/voice/{chat}/pratik_sample.wav")
        send_text(chat,"🎙️ Voice sample private R2 मध्ये सुरक्षित सेव्ह झाला. GitHub मध्ये sample commit केलेला नाही.")
        return
    if mode!="swap": raise ValueError("Unknown pipeline mode")
    lang=os.environ.get("INPUT_LANG","mr").lower();dress=os.environ.get("INPUT_DRESS","default")
    video=WORK/"input.mp4";audio=WORK/"dialogue.wav";plate=WORK/"background.png";output=WORK/"final.mp4"
    send_text(chat,"⚙️ CPU pose tracking, person segmentation, background reconstruction आणि 2D rig rendering सुरू.")
    tg_file(file_id,video)
    sample=None
    if lang in {"hi","en"}:
        sample=WORK/"pratik_sample.wav";get_private(f"reels-swapper/voice/{chat}/pratik_sample.wav",sample)
    spoken=make_voice(str(video),str(audio),lang,os.environ.get("INPUT_TEXT",""),str(sample) if sample else None)
    stats=make_clean_plate(str(video),str(plate))
    rig=WORK/"rig";rig.mkdir(exist_ok=True)
    from untraced_2d_engine.rig_authoring import DEFAULT_REQUIRED_RIG_PARTS
    for part in DEFAULT_REQUIRED_RIG_PARTS: get_private(rig_key(dress,part+".png"),rig/(part+".png"))
    for name in ("mouth_closed.png","mouth_half.png","mouth_open.png"):
        get_private_optional(rig_key(dress,name),rig/name)
    rendered=render(str(video),str(plate),str(audio),str(rig),str(output))
    send_video(chat,output,f"🔥 UNTRACED Reel | Outfit: {dress} | Language: {lang}\n{spoken[:180]}")
    send_text(chat,"✅ Reel delivered. Pose keyframes: "+str(rendered["pose_keyframes"])+
      ". Background method: "+stats["camera_assumption"]+".")
if __name__=="__main__":
    try: main()
    except Exception as exc:
        chat=os.environ.get("INPUT_CHAT_ID","")
        if chat:
            try: send_text(chat,"🔴 Reel processing stopped safely: "+str(exc)[:700])
            except Exception: pass
        raise
