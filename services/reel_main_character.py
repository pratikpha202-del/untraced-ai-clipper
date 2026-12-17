"""Conservative main-speaker selection from tracked face/mouth observations.

This module does not perform face detection or diarization itself. The video
pipeline supplies observations from a face tracker and speech-active intervals.
It ranks candidates using mouth motion during speech, visibility, centrality and
screen presence. Ambiguous clips are explicitly rejected for manual review.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class SpeakerCandidate:
    track_id: str
    observations: tuple[dict, ...]


@dataclass(frozen=True)
class SpeakerDecision:
    selected_track_id: str | None
    confidence: float
    ambiguous: bool
    ranked: tuple[dict, ...]
    policy: str = "main_speaker_only"


def _overlap_speech(timestamp: float, speech_intervals: Iterable[tuple[float, float]]) -> bool:
    return any(start <= timestamp <= end for start, end in speech_intervals)


def select_main_speaker(
    candidates: Iterable[SpeakerCandidate],
    speech_intervals: Iterable[tuple[float, float]],
    *,
    minimum_observations: int = 5,
    minimum_confidence: float = 0.58,
    minimum_margin: float = 0.12,
) -> SpeakerDecision:
    """Choose the strongest visible speaking face; refuse close/weak decisions.

    Each observation: {t: seconds, mouth_motion: 0..1, bbox: [x1,y1,x2,y2]}
    where bbox coordinates are normalized to 0..1. Speech intervals are
    (start_seconds, end_seconds). This is a ranking heuristic, not a substitute
    for human review on overlapping dialogue or occluded faces.
    """
    intervals = tuple((float(a), float(b)) for a, b in speech_intervals if b >= a)
    scored = []
    for candidate in candidates:
        obs = [o for o in candidate.observations if isinstance(o, dict) and "t" in o]
        if len(obs) < minimum_observations:
            continue
        speaking = [o for o in obs if _overlap_speech(float(o["t"]), intervals)]
        if not speaking:
            continue
        motions = [max(0.0, min(1.0, float(o.get("mouth_motion", 0.0)))) for o in speaking]
        boxes = [o.get("bbox", [0.0, 0.0, 0.0, 0.0]) for o in obs]
        areas = []
        centers = []
        for box in boxes:
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            x1, y1, x2, y2 = (max(0.0, min(1.0, float(v))) for v in box)
            areas.append(max(0.0, x2 - x1) * max(0.0, y2 - y1))
            centers.append(1.0 - min(1.0, abs(((x1 + x2) / 2.0) - 0.5) * 2.0))
        if not areas:
            continue
        mouth_score = sum(motions) / len(motions)
        speech_coverage = len(speaking) / len(obs)
        presence = min(1.0, len(obs) / max(minimum_observations * 4, 1))
        area_score = min(1.0, (sum(areas) / len(areas)) / 0.18)
        center_score = sum(centers) / len(centers) if centers else 0.0
        # Speech-synchronous mouth movement is the dominant signal.
        score = (
            0.55 * mouth_score
            + 0.20 * speech_coverage
            + 0.10 * presence
            + 0.10 * area_score
            + 0.05 * center_score
        )
        scored.append({
            "track_id": candidate.track_id,
            "score": round(score, 4),
            "mouth_motion_during_speech": round(mouth_score, 4),
            "speech_coverage": round(speech_coverage, 4),
            "observations": len(obs),
        })
    scored.sort(key=lambda item: item["score"], reverse=True)
    if not scored:
        return SpeakerDecision(None, 0.0, True, ())
    top = scored[0]["score"]
    second = scored[1]["score"] if len(scored) > 1 else 0.0
    margin = top - second
    confidence = max(0.0, min(1.0, top * min(1.0, margin / max(minimum_margin, 1e-9))))
    ambiguous = top < minimum_confidence or (len(scored) > 1 and margin < minimum_margin)
    return SpeakerDecision(
        None if ambiguous else scored[0]["track_id"],
        round(confidence, 4),
        ambiguous,
        tuple(scored),
    )
