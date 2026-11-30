import glob
import os
import re
import subprocess
import uuid

import streamlit as st

from config import MIN_CLIP_DURATION, MAX_CLIP_DURATION, OUTPUT_FOLDER
from services.youtube import get_video_info, download_video
from services.clipper import create_clip


st.set_page_config(
    page_title="UNTRACED AI CLIPPER",
    page_icon="🎬",
    layout="wide"
)

st.title("🎬 UNTRACED AI CLIPPER")
st.caption("Download videos and create vertical clips in separate workflows.")

@st.cache_data(ttl=3600)
def get_cloud_runtime_diagnostics():
    """Read the current Streamlit Cloud runtime's public egress IP."""
    import platform
    import socket
    import urllib.request

    result = {
        "hostname": socket.gethostname(),
        "python": platform.python_version(),
        "egress_ip": "unavailable",
        "ip_check": "not completed"
    }
    try:
        request = urllib.request.Request(
            "https://api.ipify.org",
            headers={"User-Agent": "UNTRACED-AI-CLIPPER/1.0"}
        )
        with urllib.request.urlopen(request, timeout=6) as response:
            result["egress_ip"] = response.read().decode("utf-8").strip()
            result["ip_check"] = "success"
    except Exception as error:
        result["ip_check"] = f"failed: {type(error).__name__}: {error}"
    return result


# Log runtime details to Streamlit Cloud logs (not to the public app UI).
_cloud_diag = get_cloud_runtime_diagnostics()
print(
    "[UNTRACED CLOUD DIAGNOSTICS] "
    f"hostname={_cloud_diag['hostname']} "
    f"python={_cloud_diag['python']} "
    f"egress_ip={_cloud_diag['egress_ip']} "
    f"ip_check={_cloud_diag['ip_check']}",
    flush=True
)


download_tab, reels_tab = st.tabs([
    "⬇️ YouTube Video Download",
    "🎬 Reels Generator"
])


def safe_filename(value):
    cleaned = re.sub(r"[^A-Za-z0-9 _-]", "_", value)
    return cleaned.strip(" _")[:50] or "video"


def get_local_video_duration(video_path):
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            video_path
        ],
        capture_output=True,
        text=True,
        check=True
    )
    return int(float(result.stdout.strip()))


with download_tab:
    st.subheader("Download YouTube Video")
    st.write("Paste a YouTube video or Shorts link. This section only downloads the source video.")

    video_url = st.text_input(
        "YouTube URL",
        placeholder="Paste YouTube video link...",
        key="youtube_download_url"
    )

    if st.button("⬇️ Download Video", use_container_width=True, key="download_youtube"):
        if not video_url.strip():
            st.warning("Please enter a YouTube URL.")
        else:
            try:
                os.makedirs("downloads", exist_ok=True)

                with st.spinner("Checking YouTube video..."):
                    info = get_video_info(video_url.strip())

                st.write("**Title:**", info.get("title", "YouTube Video"))
                st.write("**Duration:**", info.get("duration", "Unknown"), "seconds")

                with st.spinner("Downloading source video..."):
                    video_path = download_video(video_url.strip())

                if os.path.isfile(video_path):
                    st.success("Video downloaded successfully.")
                    st.video(video_path)
                    with open(video_path, "rb") as video_file:
                        st.download_button(
                            "Save video to device",
                            data=video_file.read(),
                            file_name=os.path.basename(video_path),
                            mime="video/mp4",
                            key="save_downloaded_source"
                        )
                else:
                    st.error("Download finished but the video file was not found.")
            except Exception as error:
                st.error(f"Download failed: {error}")
                st.info(
                    "If YouTube returns HTTP 403, the hosting server may be blocked. "
                    "Separating this section does not by itself remove that restriction."
                )


with reels_tab:
    st.subheader("Create Reels / Shorts")
    st.write("Choose a video downloaded above, or upload a video from your device.")

    os.makedirs("downloads", exist_ok=True)
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)

    downloaded_videos = []
    for pattern in ("*.mp4", "*.mkv", "*.webm", "*.mov"):
        downloaded_videos.extend(glob.glob(os.path.join("downloads", pattern)))
    downloaded_videos = sorted(set(downloaded_videos), key=os.path.getmtime, reverse=True)

    source_type = st.radio(
        "Choose video source",
        ["Previously downloaded video", "Upload a video"],
        horizontal=True,
        key="reels_source_type"
    )

    selected_video = None

    if source_type == "Previously downloaded video":
        if downloaded_videos:
            selected_video = st.selectbox(
                "Select a video",
                downloaded_videos,
                format_func=lambda path: os.path.basename(path),
                key="reels_downloaded_video"
            )
        else:
            st.info("No downloaded videos found. First download a video or choose Upload a video.")
    else:
        uploaded_video = st.file_uploader(
            "Upload source video",
            type=["mp4", "mov", "mkv", "webm"],
            key="reels_upload"
        )
        if uploaded_video is not None:
            extension = os.path.splitext(uploaded_video.name)[1].lower() or ".mp4"
            selected_video = os.path.join(
                "downloads",
                f"uploaded_{uuid.uuid4().hex}{extension}"
            )
            with open(selected_video, "wb") as destination:
                destination.write(uploaded_video.getbuffer())

    col1, col2 = st.columns(2)
    with col1:
        clips_count = st.selectbox(
            "Number of clips",
            [1, 2, 3, 4, 5],
            index=1,
            key="reels_clips_count"
        )
    with col2:
        clip_duration = st.selectbox(
            "Clip duration (seconds)",
            [30, 35, 40, 45],
            index=0,
            key="reels_clip_duration"
        )

    if st.button("🎬 Generate Reels", use_container_width=True, key="generate_reels"):
        if not selected_video or not os.path.isfile(selected_video):
            st.warning("Please select or upload a source video.")
        else:
            try:
                with st.spinner("Reading video duration..."):
                    video_duration = get_local_video_duration(selected_video)

                if video_duration < MIN_CLIP_DURATION:
                    st.error(
                        f"Video is too short. Minimum duration is {MIN_CLIP_DURATION} seconds."
                    )
                else:
                    actual_clip_duration = min(
                        clip_duration,
                        MAX_CLIP_DURATION,
                        video_duration
                    )
                    max_start = max(0, video_duration - actual_clip_duration)
                    title = safe_filename(os.path.splitext(os.path.basename(selected_video))[0])

                    progress = st.progress(0)
                    generated_clips = []

                    for index in range(clips_count):
                        start_time = (
                            0 if clips_count == 1
                            else int(max_start * index / (clips_count - 1))
                        )
                        output_path = os.path.join(
                            OUTPUT_FOLDER,
                            f"{title}_reel_{index + 1}.mp4"
                        )

                        with st.spinner(f"Creating reel {index + 1} of {clips_count}..."):
                            create_clip(
                                selected_video,
                                start_time,
                                actual_clip_duration,
                                output_path
                            )

                        generated_clips.append(output_path)
                        progress.progress((index + 1) / clips_count)

                    st.success("Reels generated successfully.")
                    for index, clip_path in enumerate(generated_clips, start=1):
                        st.markdown(f"**Reel {index}**")
                        st.video(clip_path)
                        with open(clip_path, "rb") as clip_file:
                            st.download_button(
                                f"⬇️ Download Reel {index}",
                                data=clip_file.read(),
                                file_name=os.path.basename(clip_path),
                                mime="video/mp4",
                                key=f"download_reel_{index}"
                            )
            except Exception as error:
                st.error(f"Reel generation failed: {error}")


st.divider()
st.caption("UNTRACED | AI VIDEO CLIPPER")
