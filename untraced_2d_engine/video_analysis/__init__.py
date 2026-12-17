"""Local video analysis and measured-pose retargeting helpers.

Analysis measurements are not reconstructed art; pose retargeting requires
landmarks supplied by a separate pose-estimation stage.
"""
from .extract import analyze_video, sample_frame_times, summarize_probe
from .retarget import PoseRetargetError, retarget_pose_sequence, retarget_pose_to_character_rig
from .pose_estimation import PoseExtractionError, extract_pose_sequence
from .pose_pipeline import PosePipelineError, analyze_video_to_rig_motion
from .segmentation import SegmentationError, segment_person_sequence
from .background_reconstruction import BackgroundReconstructionError, reconstruct_background_plate
from .compositing import CompositingError, composite_replacement_frames, mux_original_audio, compose_replacement_video

__all__ = [
    "analyze_video",
    "sample_frame_times",
    "summarize_probe",
    "PoseRetargetError",
    "retarget_pose_sequence",
    "retarget_pose_to_character_rig",
    "PoseExtractionError",
    "extract_pose_sequence",
    "PosePipelineError",
    "analyze_video_to_rig_motion",
    "SegmentationError",
    "segment_person_sequence",
    "BackgroundReconstructionError",
    "reconstruct_background_plate",
    "CompositingError",
    "composite_replacement_frames",
    "mux_original_audio",
    "compose_replacement_video",
]
