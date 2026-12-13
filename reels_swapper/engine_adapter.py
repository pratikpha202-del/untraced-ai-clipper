"""Adapter to the repository-owned rig assembler, IK data and renderer."""
from __future__ import annotations
import json,os,subprocess
from pathlib import Path
from untraced_2d_engine.rig_assembler import build_character_rig_layout
from untraced_2d_engine.engine import render_project,encode_video
from .pose_animator import sample_pose_keyframes

def _source_size(path):
    import cv2
    cap=cv2.VideoCapture(path);w=cap.get(cv2.CAP_PROP_FRAME_WIDTH);h=cap.get(cv2.CAP_PROP_FRAME_HEIGHT);cap.release()
    return max(1.0,float(w)),max(1.0,float(h))

def render(input_video,clean_plate,voice_wav,rig_dir,output_mp4,fps=24):
    root=Path("reels_swapper/.work/engine_project").resolve();root.mkdir(parents=True,exist_ok=True)
    assets=root/"assets";assets.mkdir(exist_ok=True)
    (assets/"background.png").write_bytes(Path(clean_plate).read_bytes())
    source=Path(rig_dir)
    for item in source.glob("*.png"): (assets/item.name).write_bytes(item.read_bytes())
    layout=build_character_rig_layout("untraced_reel_character",assets)
    samples,duration=sample_pose_keyframes(input_video)
    if duration<=0: raise RuntimeError("Invalid source duration")
    sw,sh=_source_size(input_video)
    torso_width=max(1.0,float(layout["rig_layout"]["torso_bbox"][0]))
    scale=max(.12,min(1.8,samples[0]["scale_hint"]/(torso_width*.94)))
    def xy(s):
        x=s["x"]*1080/sw;y=s["y"]*1920/sh+330*scale
        return max(80,min(1000,x)),max(260,min(1780,y))
    root_keys=[];left=[];right=[];head=[]
    for s in samples:
        x,y=xy(s);t=s["time"]
        root_keys.append({"time":t,"x":x,"y":y})
        left.append({"time":t,"rotation":s["left_arm_rotation"]-90})
        right.append({"time":t,"rotation":s["right_arm_rotation"]-90})
        head.append({"time":t,"rotation":s["head_rotation"]})
    ids={p["id"] for p in layout["rig"]};motion={}
    if "left_upper_arm" in ids: motion["left_upper_arm"]={"keyframes":left}
    if "right_upper_arm" in ids: motion["right_upper_arm"]={"keyframes":right}
    if "head" in ids: motion["head"]={"keyframes":head}
    mouth=next((p for p in layout["rig"] if p["id"]=="mouth"),None)
    if mouth:
        states={}
        for state in ("closed","half","open"):
            filename=f"mouth_{state}.png"
            if (assets/filename).is_file(): states[state]=filename
        if len(states)>=2: mouth["states"]=states
    project={"title":"UNTRACED Character Replacement","fps":fps,"aspect_ratio":"9:16",
      "characters":{"untraced_reel_character":{"display_name":"UNTRACED Character",
        "identity_lock":True,"rig":layout["rig"],"ik_chains":layout["ik_chains"]}},
      "scenes":[{"id":"replacement","duration":max(.1,duration),"background":"assets/background.png",
        "sprites":[{"id":"hero","character_id":"untraced_reel_character",
          "x":xy(samples[0])[0],"y":xy(samples[0])[1],"scale":scale,
          "keyframes":root_keys,"part_motion":motion}]}]}
    if mouth and mouth.get("states"):
        recognizer="rhubarb" if os.getenv("RHUBARB_BIN") else "amplitude"
        project["audio_lipsync"]={"character_id":"untraced_reel_character",
          "part_id":"mouth","asset":"dialogue.wav","recognizer":recognizer,
          "rhubarb_recognizer":"phonetic"}
    (root/"dialogue.wav").write_bytes(Path(voice_wav).read_bytes())
    project_file=root/"project.json";project_file.write_text(json.dumps(project,ensure_ascii=False),encoding="utf-8")
    frames=root/"frames";render_project(project_file,frames,aspect="9:16",fps=fps)
    # Preserve the source reel's full duration even when replacement speech is shorter.
    padded=root/"dialogue_padded.wav"
    subprocess.run(["ffmpeg","-y","-i",str(voice_wav),"-af","apad","-t",str(duration),
        "-ar","48000","-ac","2",str(padded)],check=True,capture_output=True)
    encode_video(frames,output_mp4,fps=fps,narration=padded)
    return {"duration_seconds":duration,"pose_keyframes":len(samples),"fps":fps}
