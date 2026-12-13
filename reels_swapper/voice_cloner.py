"""Marathi TTS plus private-sample XTTS-v2 for Hindi/English."""
from __future__ import annotations
import asyncio, os, subprocess
from pathlib import Path
from faster_whisper import WhisperModel

def transcribe(video: str)->str:
    model=WhisperModel("base",device="cpu",compute_type="int8")
    segments,_=model.transcribe(video,beam_size=3,vad_filter=True)
    return " ".join(part.text.strip() for part in segments).strip()

def _piper(text: str,output: Path)->bool:
    binary,model=os.getenv("PIPER_BIN"),os.getenv("PIPER_MR_MODEL")
    if not binary or not model or not Path(binary).is_file() or not Path(model).is_file(): return False
    subprocess.run([binary,"--model",model,"--output_file",str(output)],input=text,text=True,check=True,timeout=300)
    return output.is_file() and output.stat().st_size>0

async def _edge(text: str,output: Path,voice: str):
    import edge_tts
    mp3=output.with_suffix(".edge.mp3")
    await edge_tts.Communicate(text,voice).save(str(mp3))
    subprocess.run(["ffmpeg","-y","-i",str(mp3),"-ar","22050","-ac","1",str(output)],check=True,capture_output=True)
    mp3.unlink(missing_ok=True)

def make_voice(video: str,output_wav: str,lang: str,custom_text: str,
               private_sample: str|None=None)->str:
    text=custom_text.strip() or transcribe(video)
    if not text: raise RuntimeError("No dialogue detected. Use /swap text=... to provide dialogue.")
    target=Path(output_wav)
    if lang=="mr":
        if not _piper(text,target):
            asyncio.run(_edge(text,target,os.getenv("EDGE_MR_VOICE","mr-IN-AarohiNeural")))
    elif lang in {"hi","en"}:
        if not private_sample or not Path(private_sample).is_file():
            raise RuntimeError("Hindi/English cloning needs your private /setvoice sample in R2.")
        from TTS.api import TTS
        model=TTS("tts_models/multilingual/multi-dataset/xtts_v2",gpu=False)
        model.tts_to_file(text=text,speaker_wav=private_sample,language=lang,file_path=str(target))
    else: raise ValueError("lang must be mr, hi or en")
    if not target.is_file() or target.stat().st_size==0: raise RuntimeError("TTS produced no audio")
    return text
