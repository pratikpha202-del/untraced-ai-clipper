"""Static-camera person segmentation and background-plate reconstruction."""
from __future__ import annotations
import cv2, numpy as np
from pathlib import Path
import mediapipe as mp

def make_clean_plate(video_path: str, output_png: str, sample_count: int = 15) -> dict:
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError("Cannot open input video")
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if total < 2:
        cap.release()
        raise RuntimeError("Input video is too short")
    indices = np.linspace(0, total - 1, min(sample_count, total), dtype=int)
    frames = []
    for idx in indices:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
        ok, frame = cap.read()
        if ok:
            frames.append(frame)
    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
    ok, first = cap.read()
    if not ok or not frames:
        cap.release()
        raise RuntimeError("Could not sample source frames")
    h, w = first.shape[:2]
    with mp.solutions.selfie_segmentation.SelfieSegmentation(model_selection=1) as segmenter:
        masks = []
        for frame in frames:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            result = segmenter.process(rgb)
            mask = (result.segmentation_mask > 0.35).astype(np.uint8) * 255
            mask = cv2.dilate(mask, np.ones((15, 15), np.uint8), iterations=2)
            masks.append(mask)
    # Temporal median removes moving foreground where the camera/background are static.
    median = np.median(np.stack(frames, axis=0), axis=0).astype(np.uint8)
    union = np.maximum.reduce(masks)
    union = cv2.GaussianBlur(union, (0, 0), 3)
    hard = (union > 32).astype(np.uint8) * 255
    # Inpaint residual holes around the person after temporal-median reconstruction.
    plate = cv2.inpaint(median, hard, 7, cv2.INPAINT_TELEA)
    cv2.imwrite(output_png, plate)
    cap.release()
    return {"width": w, "height": h, "samples": len(frames),
            "camera_assumption": "static", "mask_coverage": round(float(np.mean(hard > 0)), 4)}
