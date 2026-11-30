
import os
import glob
import streamlit as st

from config import (
    CLIPS_PER_VIDEO,
    MIN_CLIP_DURATION,
    MAX_CLIP_DURATION,
    OUTPUT_FOLDER
)

from services.youtube import get_video_info, download_video
from services.clipper import create_clip


st.set_page_config(
    page_title="UNTRACED AI CLIPPER",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 UNTRACED AI CLIPPER")
st.caption("Turn YouTube videos into Shorts automatically")

st.divider()

st.subheader("📹 Enter YouTube Video")

video_url = st.text_input(
    "YouTube Video URL",
    placeholder="Paste your YouTube link here..."
)

col1, col2 = st.columns(2)

with col1:
    clips_count = st.selectbox(
        "Clips per video",
        [2, 3, 4, 5],
        index=0
    )

with col2:
    clip_duration = st.selectbox(
        "Clip duration (seconds)",
        [30, 35, 40, 45],
        index=0
    )

st.divider()

if st.button("🚀 DOWNLOAD & GENERATE CLIPS", use_container_width=True):

    if not video_url.strip():
        st.warning("Please enter a YouTube URL.")

    else:
        try:
            with st.spinner("Checking YouTube video..."):
                info = get_video_info(video_url.strip())

            title = info.get("title", "YouTube Video")
            video_duration = info.get("duration", 0)

            st.success("Video information fetched!")
            st.write("**Title:**", title)
            st.write("**Duration:**", video_duration, "seconds")

            if not video_duration:
                st.error("Unable to detect video duration.")
                st.stop()

            if video_duration < MIN_CLIP_DURATION:
                st.error("Video is too short to create clips.")
                st.stop()

            actual_clip_duration = min(
                clip_duration,
                MAX_CLIP_DURATION,
                int(video_duration)
            )

            os.makedirs("downloads", exist_ok=True)
            os.makedirs(OUTPUT_FOLDER, exist_ok=True)

            with st.spinner("Downloading video..."):
                video_path = download_video(video_url.strip())

            if not os.path.exists(video_path):
                possible_files = glob.glob("downloads/*")
                possible_files = [
                    f for f in possible_files
                    if os.path.isfile(f)
                ]

                if not possible_files:
                    st.error("Downloaded video file was not found.")
                    st.stop()

                video_path = max(
                    possible_files,
                    key=os.path.getmtime
                )

            st.success("Video downloaded successfully!")

            safe_title = "".join(
                c if c.isalnum() or c in " _-" else "_"
                for c in title
            )[:40]

            max_start = max(
                0,
                int(video_duration) - actual_clip_duration
            )

            if max_start < 0:
                st.error("Video duration is insufficient.")
                st.stop()

            progress = st.progress(0)
            generated = []

            for i in range(clips_count):

                if clips_count == 1:
                    start_time = 0
                else:
                    start_time = int(
                        max_start * i / (clips_count - 1)
                    )

                output_path = os.path.join(
                    OUTPUT_FOLDER,
                    f"{safe_title}_clip_{i + 1}.mp4"
                )

                with st.spinner(
                    f"Creating clip {i + 1} of {clips_count}..."
                ):
                    create_clip(
                        video_path,
                        start_time,
                        actual_clip_duration,
                        output_path
                    )

                generated.append(output_path)
                progress.progress((i + 1) / clips_count)

            st.success("🎉 Clips generated successfully!")

            st.subheader("Your Generated Clips")

            for i, clip_path in enumerate(generated):

                st.markdown(f"### Clip {i + 1}")

                st.video(clip_path)

                with open(clip_path, "rb") as file:
                    st.download_button(
                        label=f"⬇️ Download Clip {i + 1}",
                        data=file.read(),
                        file_name=os.path.basename(clip_path),
                        mime="video/mp4",
                        key=f"download_{i}"
                    )

        except Exception as e:
            st.error(f"Something went wrong: {e}")

st.divider()

st.caption("UNTRACED | AI VIDEO CLIPPER")
