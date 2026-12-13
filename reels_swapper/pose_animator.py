"""CPU MediaPipe pose sampling for the existing UNTRACED rig renderer."""
from __future__ import annotations
import math,cv2,mediapipe as mp

def _angle(a,b): return math.degrees(math.atan2(b[1]-a[1],b[0]-a[0]))

def sample_pose_keyframes(video: str,fps_out: int=8,max_samples: int=240):
    cap=cv2.VideoCapture(video)
    if not cap.isOpened(): raise RuntimeError("Cannot open video for pose tracking")
    fps=cap.get(cv2.CAP_PROP_FPS) or 30.0
    count=int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration=count/fps if count else 0
    stride=max(1,int(round(fps/fps_out)),int(math.ceil(count/max_samples)) if count else 1)
    output=[]
    with mp.solutions.pose.Pose(static_image_mode=False,model_complexity=0,
        enable_segmentation=False,min_detection_confidence=0.45,min_tracking_confidence=0.45) as pose:
        index=0
        while True:
            ok,frame=cap.read()
            if not ok: break
            if index%stride==0:
                h,w=frame.shape[:2]
                result=pose.process(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB))
                if result.pose_landmarks:
                    lm=result.pose_landmarks.landmark
                    def pt(i): return (float(lm[i].x*w),float(lm[i].y*h))
                    ls,rs,le,re=pt(11),pt(12),pt(13),pt(14);nose=pt(0)
                    mid=((ls[0]+rs[0])/2,(ls[1]+rs[1])/2)
                    width=math.hypot(ls[0]-rs[0],ls[1]-rs[1])
                    if width>8:
                        output.append({"time":round(index/fps,3),"x":mid[0],"y":mid[1],
                          "scale_hint":width,"head_rotation":max(-18,min(18,_angle(mid,nose)+90)),
                          "left_arm_rotation":max(-100,min(100,_angle(ls,le)+90)),
                          "right_arm_rotation":max(-100,min(100,_angle(rs,re)+90))})
            index+=1
    cap.release()
    if not output: raise RuntimeError("MediaPipe could not detect a person.")
    return output,duration
