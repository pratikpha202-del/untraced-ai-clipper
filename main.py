
import streamlit as st
from config import (
    YOUTUBE_CHANNEL_URL,
    CLIPS_PER_VIDEO,
    MIN_CLIP_DURATION,
    MAX_CLIP_DURATION,
    OUTPUT_FOLDER
)
from services.youtube import get_video_info

st.set_page_config(
    page_title="UNTRACED AI CLIPPER",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 UNTRACED AI CLIPPER")
st.caption("AI Powered YouTube Shorts & Reels Creator")

st.divider()

st.subheader("📹 YouTube Video")

video_url = st.text_input(
    "Paste YouTube Video URL",
    value=""
)

col1, col2 = st.columns(2)

with col1:
    clips_count = st.selectbox(
        "Clips per video",
        [2, 3, 4, 5],
        index=[2, 3, 4, 5].index(CLIPS_PER_VIDEO)
        if CLIPS_PER_VIDEO in [2, 3, 4, 5] else 0
    )

with col2:
    clip_duration = st.selectbox(
        "Clip Duration",
        [30, 35, 40, 45],
        index=0
    )

st.caption(
    f"Allowed duration: {MIN_CLIP_DURATION}–{MAX_CLIP_DURATION} seconds"
)

if st.button("🔍 CHECK VIDEO", use_container_width=True):
    if not video_url.strip():
        st.warning("Please enter a YouTube URL.")
    else:
        try:
            with st.spinner("Fetching video information..."):
                info = get_video_info(video_url.strip())

            st.success("Video information fetched!")

            st.subheader(info.get("title", "YouTube Video"))

            st.write("**Channel:**", info.get("uploader", "Unknown"))
            st.write("**Duration:**", info.get("duration", 0), "seconds")
            st.write("**Clips requested:**", clips_count)
            st.write("**Clip duration:**", clip_duration, "seconds")

        except Exception as e:
            st.error(f"Unable to fetch video: {e}")

st.divider()

st.caption("UNTRACED | AI VIDEO CLIPPING")
