import glob
import os
import re
import subprocess
import uuid

import streamlit as st

from config import MIN_CLIP_DURATION, MAX_CLIP_DURATION, OUTPUT_FOLDER
from services.youtube import get_video_info, download_video
from services.clipper import create_clip
from services.studio_project import create_project
from services.gemini_tts import generate_narration
from services.video_renderer import render_slideshow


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


download_tab, reels_tab, studio_tab = st.tabs([
    "⬇️ YouTube Video Download",
    "🎬 Reels Generator",
    "✨ AI Content Studio"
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



with studio_tab:
    st.subheader("✨ UNTRACED AI Content Studio")
    st.caption("Topic → Google Flow scene prompts → narration → MP4 render")

    topic = st.text_input(
        "Video topic",
        placeholder="Example: 7 mysterious places on Earth",
        key="studio_topic",
    )
    if st.button("📁 Create Studio Project", key="studio_create_project"):
        try:
            project = create_project(topic)
            st.session_state["studio_project_folder"] = project["folder"]
            st.success(f"Project created: {project['project_id']}")
        except Exception as error:
            st.error(f"Project creation failed: {error}")

    project_folder = st.session_state.get("studio_project_folder")
    if project_folder and os.path.isdir(project_folder):
        st.info(f"Active project: {project_folder}")
        manifest_path = os.path.join(project_folder, "project.json")
        guide_path = os.path.join(project_folder, "FLOW_IMPORT_GUIDE.md")
        with open(manifest_path, "rb") as manifest_file:
            st.download_button(
                "⬇️ Download scene prompts (JSON)",
                data=manifest_file.read(),
                file_name="project.json",
                mime="application/json",
                key="studio_download_manifest",
            )
        with open(guide_path, "rb") as guide_file:
            st.download_button(
                "⬇️ Download Google Flow import guide",
                data=guide_file.read(),
                file_name="FLOW_IMPORT_GUIDE.md",
                mime="text/markdown",
                key="studio_download_flow_guide",
            )

        st.markdown("**Step 1 — Generate images in Google Flow**")
        st.write("Use the prompts in the JSON file inside Google Flow, export the images, then upload them below. Flow generation itself is not automated by a public API in this version.")
        flow_uploads = st.file_uploader(
            "Upload exported Google Flow scene images",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
            key="studio_flow_images",
        )
        if st.button("📥 Import scene images", key="studio_import_images"):
            if not flow_uploads:
                st.warning("Upload at least one exported scene image.")
            else:
                image_dir = os.path.join(project_folder, "flow_images")
                for index, uploaded in enumerate(flow_uploads, start=1):
                    extension = os.path.splitext(uploaded.name)[1].lower() or ".png"
                    target = os.path.join(image_dir, f"scene_{index:03d}{extension}")
                    with open(target, "wb") as image_file:
                        image_file.write(uploaded.getbuffer())
                st.success(f"Imported {len(flow_uploads)} scene image(s).")

        st.markdown("**Step 2 — Add your narration script**")
        script_text = st.text_area(
            "Narration script",
            height=220,
            placeholder="Paste your completed 7–10 minute narration script here...",
            key="studio_script_text",
        )
        voice = st.selectbox(
            "Narrator voice",
            ["Kore", "Charon", "Aoede", "Fenrir", "Puck"],
            key="studio_voice",
        )
        if st.button("🎙️ Generate narration with Gemini", key="studio_generate_voice"):
            if not script_text.strip():
                st.warning("Add a narration script first.")
            else:
                try:
                    audio_path = os.path.join(project_folder, "audio", "narration.wav")
                    with st.spinner("Generating narration with Gemini TTS..."):
                        generate_narration(script_text, audio_path, voice=voice)
                    st.session_state["studio_audio_path"] = audio_path
                    st.success("Narration generated.")
                    st.audio(audio_path)
                except Exception as error:
                    st.error(f"Voice generation failed: {error}")

        audio_path = st.session_state.get("studio_audio_path")
        if audio_path and os.path.isfile(audio_path):
            st.markdown("**Step 3 — Render the long-form video**")
            if st.button("🎬 Render YouTube video", key="studio_render_video"):
                image_dir = os.path.join(project_folder, "flow_images")
                image_paths = sorted(
                    os.path.join(image_dir, name)
                    for name in os.listdir(image_dir)
                    if name.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
                )
                if not image_paths:
                    st.warning("Import Google Flow images before rendering.")
                else:
                    output_path = os.path.join(project_folder, "video", "youtube_long_form.mp4")
                    try:
                        with st.spinner("Rendering video with FFmpeg..."):
                            render_slideshow(
                                image_paths,
                                audio_path,
                                output_path,
                                aspect="16:9",
                            )
                        st.success("Long-form video rendered.")
                        st.video(output_path)
                        with open(output_path, "rb") as output_file:
                            st.download_button(
                                "⬇️ Download YouTube MP4",
                                data=output_file.read(),
                                file_name="UNTRACED_youtube_video.mp4",
                                mime="video/mp4",
                                key="studio_download_video",
                            )
                    except Exception as error:
                        st.error(f"Video rendering failed: {error}")

    st.caption("This first Studio build handles project setup, Flow image import, Gemini narration, and long-form rendering. Automatic script writing, Shorts/Reels extraction, persistent background jobs, and cloud storage are still pending.")

st.divider()
st.caption("UNTRACED | AI CONTENT STUDIO")
