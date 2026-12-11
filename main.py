import glob
import os
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

import streamlit as st

from config import MIN_CLIP_DURATION, MAX_CLIP_DURATION, OUTPUT_FOLDER
from services.youtube import get_video_info, download_video
from services.clipper import create_clip
from services.studio_project import create_project, build_script_scene_plan
from services.gemini_tts import generate_narration
from services.video_renderer import render_slideshow
from services.scene_timing import scene_durations_from_whisper
from services.gemini_script import generate_video_script
from services.anime_canvas_preview import render_anime_canvas_preview
from services.subtitles import create_srt
from services.shorts import create_vertical_shorts
from services.social_teasers import create_facebook_teasers
from services.jobs import enqueue_topic_job, enqueue_render_job, get_job_status
from services.studio_readiness import build_readiness_report
from services.studio_workspace import list_projects, load_project
from services.character_library import inspect_character_library
from services.timeline_preview import build_timeline_preview, TimelinePlanError
from services.storage import download_file, upload_file, storage_configured, upload_social_media, delete_object
from services.flow_assets import sync_flow_assets
from services.metadata import generate_metadata
from services.highlights import select_highlight_starts
from services.instagram import publish_reel
from services.meta_instagram_oauth import (
    authorization_url as meta_instagram_authorization_url,
    configured as meta_instagram_oauth_configured,
    handle_callback as handle_meta_instagram_callback,
    meta_instagram_config,
)
from services.social_accounts import verify_youtube_channel_url, verify_instagram_profile_url
from services.auth_center import render_account_center, integration_status, permission_policy, save_permission_choice, complete_permission_onboarding
from services.youtube_oauth import (
    authorization_url, handle_oauth_callback, oauth_configured, publish_video, youtube_oauth_config,
)
from untraced_2d_engine.video_analysis import analyze_video
from services.google_drive import (
    authorization_url as drive_authorization_url,
    drive_oauth_config,
    handle_oauth_callback as handle_drive_oauth_callback,
    oauth_configured as drive_oauth_configured,
    connected as drive_connected,
    verify_connection as drive_verify_connection,
    disconnect as drive_disconnect,
    restore_drive_token,
    upload_file as drive_upload_file,
    get_access_token as drive_get_access_token,
    get_file_metadata as drive_get_file_metadata,
    list_folder_files as drive_list_folder_files,
)
from services.google_drive_picker import drive_picker_config, build_drive_folder_picker
from services.drive_asset_library import import_pack_to_drive
from services.drive_asset_import import import_selected_assets as import_drive_assets_to_project
from services.scene_asset_planning import build_project_scene_asset_plan
from services.scene_asset_render import prepare_scene_images_from_asset_plan
from services.openverse_asset_library import import_openverse_to_drive, seed_openverse_starter_library



st.set_page_config(
    page_title="UNTRACED AI CLIPPER",
    page_icon="🎬",
    layout="wide"
)

st.title("✦ UNTRACED")
st.caption("AI Creator Workspace · Create. Edit. Publish.")

if not render_account_center():
    st.stop()

_youtube_config = youtube_oauth_config(st.secrets)
_drive_config = drive_oauth_config(st.secrets)
_drive_callback_message = handle_drive_oauth_callback(st.session_state, st.query_params, _drive_config)
if _drive_callback_message:
    st.query_params.clear()
    st.session_state["google_drive_notice"] = _drive_callback_message
else:
    _meta_instagram_config = meta_instagram_config(st.secrets)
    _meta_instagram_callback_message = handle_meta_instagram_callback(
        st.session_state, st.query_params, _meta_instagram_config
    )
    if _meta_instagram_callback_message:
        st.query_params.clear()
        st.session_state["meta_instagram_oauth_notice"] = _meta_instagram_callback_message
    _youtube_callback_message = handle_oauth_callback(st.session_state, st.query_params, _youtube_config)
    if _youtube_callback_message:
        st.query_params.clear()
        st.session_state["youtube_oauth_notice"] = _youtube_callback_message

# Restore Drive OAuth first from the independent encrypted token backend.
# Social OAuth records may then restore from the user's private Drive vault.
restore_drive_token(st.session_state, _drive_config)

# A folder selected in Google Picker is granted to this OAuth app under drive.file.
_picker_folder_id = st.query_params.get("drive_picker_folder_id")
if _picker_folder_id:
    try:
        _picker_metadata = drive_get_file_metadata(
            str(_picker_folder_id), st.session_state, _drive_config
        )
        if _picker_metadata.get("mimeType") != "application/vnd.google-apps.folder":
            st.session_state["google_drive_picker_notice"] = "The selected Drive item is not a folder."
        else:
            st.session_state["google_drive_selected_library_folder_id"] = str(_picker_metadata["id"])
            st.session_state["google_drive_selected_library_folder_name"] = str(_picker_metadata.get("name") or "Selected folder")
            st.session_state["google_drive_picker_notice"] = "Private Drive folder selected and verified."
    except Exception as _picker_error:
        st.session_state["google_drive_picker_notice"] = (
            "Folder selection could not be verified. " + type(_picker_error).__name__
        )
    finally:
        st.query_params.clear()

_picker_notice = st.session_state.pop("google_drive_picker_notice", None)
if _picker_notice:
    if _picker_notice.endswith("verified."):
        st.success(_picker_notice)
    else:
        st.warning(_picker_notice)
from services.oauth_token_store import restore_oauth_tokens
restore_oauth_tokens(st.session_state)

_drive_notice = st.session_state.pop("google_drive_notice", None)
if _drive_notice:
    if _drive_notice.startswith("Google Drive connected"):
        st.success(_drive_notice)
    else:
        st.error(_drive_notice)
_meta_instagram_notice = st.session_state.pop("meta_instagram_oauth_notice", None)
if _meta_instagram_notice:
    if _meta_instagram_notice.startswith(("Instagram connected successfully:", "Facebook Page connected:")):
        st.success(_meta_instagram_notice)
    else:
        st.warning(_meta_instagram_notice)
_youtube_notice = st.session_state.pop("youtube_oauth_notice", None)
if _youtube_notice:
    st.success(_youtube_notice)
if st.session_state.get("youtube_oauth_token"):
    st.session_state["show_permission_centre"] = False
    st.session_state.pop("youtube_oauth_consent_url", None)


@st.dialog("UNTRACED Permission Centre", width="large")
def show_permission_centre():
    """Ask for one service choice at a time, then advance to the next service."""
    services = [
        ("YouTube publishing", "permission_youtube_publishing",
         "Upload finished videos to your YouTube channel. This is separate from Gmail sign-in."),
        ("Gemini AI", "permission_gemini_ai",
         "Use your separately configured Google AI API key for scripts, narration and metadata."),
        ("Google Drive storage", "permission_cloud_storage_r2",
         "Save project images, narration, music and finished exports to the Google Drive account you connect in Settings."),
        ("Google Flow", "permission_google_flow",
         "Use your own signed-in Google Flow browser session to generate scene images."),
    ]

    step = int(st.session_state.get("permission_step", 0))
    step = max(0, min(step, len(services) - 1))
    service_name, state_key, description = services[step]
    current = st.session_state.get(state_key, "pending")

    st.caption(f"Permission {step + 1} of {len(services)}")
    st.progress((step + 1) / len(services))
    st.subheader(service_name)
    st.write(description)
    st.caption(
        "Current choice: " +
        ("Allowed" if current == "allowed" else "Denied" if current == "denied" else "Not decided")
    )

    def record_choice(choice):
        saved = save_permission_choice(st.session_state, state_key, choice)
        if service_name == "YouTube publishing" and choice == "allowed":
            if oauth_configured(_youtube_config):
                st.session_state["youtube_oauth_consent_url"] = authorization_url(
                    _youtube_config, st.session_state
                )
            else:
                st.session_state["youtube_oauth_setup_needed"] = True
        elif service_name == "YouTube publishing" and choice == "denied":
            st.session_state.pop("youtube_oauth_consent_url", None)
            st.session_state.pop("youtube_oauth_setup_needed", None)
        if not saved:
            st.session_state["permission_storage_notice"] = (
                "Choices are saved for this session only. Configure private R2 storage "
                "to keep them across future logins."
            )
        next_step = step + 1
        if next_step >= len(services):
            complete_permission_onboarding(st.session_state)
            st.session_state["show_permission_centre"] = False
            st.session_state["permission_step"] = 0
            st.session_state["permission_flow_finished"] = True
        else:
            st.session_state["permission_step"] = next_step
        st.rerun()

    allow_col, deny_col = st.columns(2)
    with allow_col:
        if st.button("Allow", key=f"{state_key}_allow", use_container_width=True, type="primary"):
            record_choice("allowed")
    with deny_col:
        if st.button("Deny", key=f"{state_key}_deny", use_container_width=True):
            record_choice("denied")

    st.caption(
        "After you choose Allow or Deny, this card closes and the next permission appears. "
        "Deny only disables that service; it does not block the rest of the Studio."
    )




if st.session_state.get("show_permission_centre"):
    show_permission_centre()

if st.session_state.pop("permission_flow_finished", False):
    st.success("Permission setup completed. You can change these choices later in Settings → Permissions.")
if st.session_state.pop("permission_storage_notice", None):
    st.info("Permission choices are currently session-only because private R2 storage is not configured.")

if not st.session_state.get("show_permission_centre") and st.session_state.get("youtube_oauth_consent_url"):
    st.info("You allowed YouTube publishing. Complete Google's separate YouTube consent to connect your channel.")
    st.link_button(
        "Continue to Google YouTube permission",
        st.session_state["youtube_oauth_consent_url"],
        type="primary",
        use_container_width=True,
    )
elif not st.session_state.get("show_permission_centre") and st.session_state.pop("youtube_oauth_setup_needed", False):
    st.warning("YouTube publishing was allowed in UNTRACED, but its separate OAuth client still needs setup in Settings.")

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


_app_page = st.sidebar.radio(
    "WORKSPACE",
    ["📊 Dashboard", "🏠 Studio", "⚙️ Settings"],
    index=0,
    key="untraced_main_navigation"
)
if _app_page == "🏠 Studio":
    # Stateful tabs let Dashboard shortcuts open the correct Studio workspace.
    project_library_tab, download_tab, reels_tab, studio_tab, video_analysis_tab = st.tabs(
        [
            "📁 Project Library",
            "⬇️ YouTube Video Download",
            "🎬 Reels Generator",
            "✨ AI Content Studio",
            "🎞️ Video Analysis"
        ],
        key="untraced_studio_tabs",
        on_change="rerun",
    )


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


def _go_to_studio(section="✨ AI Content Studio"):
    st.session_state["untraced_studio_tabs"] = section
    st.session_state["untraced_main_navigation"] = "🏠 Studio"


def _go_to_clipper():
    _go_to_studio("🎬 Reels Generator")


def _go_to_settings():
    st.session_state["untraced_main_navigation"] = "⚙️ Settings"


if _app_page == "📊 Dashboard":
    st.markdown(
        """
        <style>
        .block-container {padding-top: 1.5rem; padding-bottom: 2.5rem; max-width: 1440px;}
        [data-testid="stAppViewContainer"] {background: radial-gradient(ellipse at 12% 0%, #18233d 0%, #0b1020 42%, #080c16 100%);}
        [data-testid="stMetric"] {background: linear-gradient(145deg, rgba(28,39,66,.88), rgba(15,23,42,.92)); border: 1px solid rgba(148,163,184,.16); padding: 16px 18px; border-radius: 16px;}
        .untraced-hero {background: linear-gradient(115deg, rgba(35,48,82,.96), rgba(32,24,68,.92) 58%, rgba(19,42,64,.92)); border: 1px solid rgba(148,163,184,.2); border-radius: 22px; padding: 28px 30px; margin: 6px 0 22px 0; box-shadow: 0 16px 44px rgba(0,0,0,.22);}
        .untraced-eyebrow {color:#a5b4fc; font-size:11px; font-weight:800; letter-spacing:2.2px; text-transform:uppercase;}
        .untraced-hero h2 {color:#f8fafc; font-size:clamp(25px,4vw,38px); line-height:1.15; margin:9px 0 8px 0; font-weight:750;}
        .untraced-hero p {color:#cbd5e1; font-size:15px; margin:0; max-width:720px;}
        .untraced-section {font-size:19px; font-weight:700; color:#f1f5f9; margin:22px 0 10px 0;}
        .untraced-mini {color:#94a3b8; font-size:12px;}
        div.stButton > button {border-radius:12px; min-height:46px; font-weight:650;}
        @media (max-width: 700px) {.untraced-hero {padding:22px 18px; border-radius:16px;} .block-container {padding-left:1rem; padding-right:1rem;}}
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        """
        <div class="untraced-hero">
          <div class="untraced-eyebrow">Your creator command centre</div>
          <h2>Make something worth watching.</h2>
          <p>One workspace for AI stories, long videos, Shorts and social publishing. Pick up where you left off and keep every project moving.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    project_manifests = glob.glob(os.path.join("projects", "*", "project.json"))
    project_video_files = glob.glob(os.path.join("projects", "*", "video", "*.mp4"))
    project_short_files = glob.glob(os.path.join("projects", "*", "exports", "vertical", "*.mp4"))
    output_short_files = glob.glob(os.path.join(OUTPUT_FOLDER, "*.mp4"))
    downloaded_files = []
    for _pattern in ("*.mp4", "*.mkv", "*.webm", "*.mov"):
        downloaded_files.extend(glob.glob(os.path.join("downloads", _pattern)))
    youtube_connected = bool(st.session_state.get("youtube_oauth_token"))
    instagram_connected = bool(
        (st.session_state.get("instagram_oauth_token") or {}).get("access_token")
    )
    drive_is_connected = drive_connected(st.session_state)

    metric_cols = st.columns(4)
    metrics = [
        ("Projects", len(project_manifests), "Your saved workspaces"),
        ("Long videos", len(project_video_files), "Rendered MP4 videos"),
        ("Shorts & Reels", len(project_short_files) + len(output_short_files), "Vertical exports"),
        ("Source videos", len(downloaded_files), "Available in this session"),
    ]
    for _col, (_label, _value, _hint) in zip(metric_cols, metrics):
        with _col:
            st.metric(_label, _value)
            st.caption(_hint)

    st.markdown('<div class="untraced-section">Quick create</div>', unsafe_allow_html=True)
    quick_cols = st.columns(3)
    with quick_cols[0]:
        st.markdown("**🎥 AI Video Studio**")
        st.caption("Turn a topic into a script, voice and video.")
        st.button("Open Video Studio  →", key="dashboard_open_studio", type="primary",
                  use_container_width=True, on_click=_go_to_studio,
                  args=("✨ AI Content Studio",))
    with quick_cols[1]:
        st.markdown("**✂️ AI Clipper**")
        st.caption("Create vertical clips from your source videos.")
        st.button("Open AI Clipper  →", key="dashboard_open_clipper",
                  use_container_width=True, on_click=_go_to_clipper)
    with quick_cols[2]:
        st.markdown("**🔗 Social & Accounts**")
        st.caption("Check publishing connections and permissions.")
        st.button("Manage Connections  →", key="dashboard_open_connections",
                  use_container_width=True, on_click=_go_to_settings)

    st.markdown('<div class="untraced-section">Recent projects</div>', unsafe_allow_html=True)
    recent_projects = sorted(
        project_manifests, key=lambda _path: os.path.getmtime(_path), reverse=True
    )[:5]
    if recent_projects:
        for _manifest in recent_projects:
            _folder = os.path.dirname(_manifest)
            _project_name = os.path.basename(_folder)
            _has_video = bool(glob.glob(os.path.join(_folder, "video", "*.mp4")))
            _has_script = os.path.isfile(os.path.join(_folder, "scripts", "narration.txt"))
            _status = "Video ready" if _has_video else ("Script ready" if _has_script else "In progress")
            _left, _right = st.columns([4, 1])
            with _left:
                st.markdown(f"**📁 {_project_name.replace('-', ' ')}**")
                st.caption(_folder)
            with _right:
                st.caption(_status)
    else:
        st.info("No projects yet. Start your first creation from AI Video Studio.")

    st.markdown('<div class="untraced-section">Production readiness</div>', unsafe_allow_html=True)
    _readiness = build_readiness_report()
    _project_stats = _readiness["projects"]
    _readiness_cols = st.columns(5)
    _readiness_metrics = [
        ("Projects", _project_stats["total"]),
        ("Scripts", _project_stats["with_script"]),
        ("Scene plans", _project_stats["with_scenes"]),
        ("Image projects", _project_stats["with_images"]),
        ("Rendered projects", _project_stats["with_video"]),
    ]
    for _col, (_label, _value) in zip(_readiness_cols, _readiness_metrics):
        with _col:
            st.metric(_label, _value)

    with st.expander("System capability checks", expanded=False):
        st.caption("These checks inspect the current app runtime and saved project files. They do not claim that an external AI provider is currently online.")
        for _capability in _readiness["capabilities"]:
            _left, _right = st.columns([3, 1])
            with _left:
                st.markdown(f"**{_capability['name']}**")
                st.caption(_capability["detail"])
            with _right:
                if _capability["status"] in {"Available", "Configured"}:
                    st.success(_capability["status"])
                elif _capability["status"] == "Manual connector":
                    st.info(_capability["status"])
                else:
                    st.warning(_capability["status"])

    if _project_stats["failed_scenes"] or _project_stats["unreadable_manifests"]:
        st.warning(
            f"Project checks found {_project_stats['failed_scenes']} failed scene(s) and "
            f"{_project_stats['unreadable_manifests']} unreadable manifest(s). "
            "Existing project files were not changed."
        )

    st.markdown('<div class="untraced-section">Connected accounts</div>', unsafe_allow_html=True)
    account_cols = st.columns(3)
    account_states = [
        ("YouTube", youtube_connected, "Publishing access"),
        ("Instagram", instagram_connected, "Meta professional account"),
        ("Google Drive", drive_is_connected, "Project file storage"),
    ]
    for _col, (_service, _connected, _description) in zip(account_cols, account_states):
        with _col:
            if _connected:
                st.success(f"{_service} · Connected")
            else:
                st.warning(f"{_service} · Not connected")
            st.caption(_description)

    st.markdown('<div class="untraced-section">Plan & payments</div>', unsafe_allow_html=True)
    plan_cols = st.columns([1, 1])
    with plan_cols[0]:
        st.markdown("**🆓 UNTRACED Free**")
        st.metric("Current plan", "FREE")
        st.caption("No subscription payment is active.")
    with plan_cols[1]:
        st.markdown("**💳 Creator Pro**")
        st.caption("Paid plans and Razorpay checkout are not activated yet.")
        st.info("Billing stays disabled until merchant setup, test-mode verification and your explicit approval. No automatic charge or paid API is enabled.")

    st.caption("Dashboard figures are based on files available in the current Streamlit session. Cloud Drive quota and cross-session analytics are not reported unless the connected provider exposes them.")


if _app_page == "🏠 Studio":
    with project_library_tab:
        st.subheader("📁 Production Project Library")
        st.caption("Browse saved productions, inspect scene progress and review source prompts. This workspace is read-only; it does not reset or overwrite existing project assets.")
        _library_projects = list_projects()
        if not _library_projects:
            st.info("No readable project manifests were found in the local projects folder. Create a project in AI Content Studio to begin.")
        else:
            _project_labels = {
                item["project_id"]: f'{item["title"]} · {item["project_id"]}'
                for item in _library_projects
            }
            _selected_project_id = st.selectbox(
                "Select a production",
                options=[item["project_id"] for item in _library_projects],
                format_func=lambda project_id: _project_labels[project_id],
                key="studio_library_project_id",
            )
            try:
                _selected_manifest = load_project(_selected_project_id)
            except (OSError, ValueError, FileNotFoundError) as _project_error:
                st.error(f"Unable to read this project safely: {_project_error}")
            else:
                _selected_scenes = _selected_manifest.get("scenes")
                if not isinstance(_selected_scenes, list):
                    _selected_scenes = []
                _selected_summary = next(
                    (item for item in _library_projects if item["project_id"] == _selected_project_id),
                    {},
                )
                _project_metrics = st.columns(4)
                for _column, (_label, _value) in zip(
                    _project_metrics,
                    [
                        ("Scenes", _selected_summary.get("scene_count", len(_selected_scenes))),
                        ("Images", _selected_summary.get("image_count", 0)),
                        ("Videos", _selected_summary.get("video_count", 0)),
                        ("Failed scenes", _selected_summary.get("failed_scenes", 0)),
                    ],
                ):
                    with _column:
                        st.metric(_label, _value)
                st.caption(
                    f"Project status: {_selected_manifest.get('status', 'unknown')} · "
                    f"Project ID: {_selected_project_id}"
                )
                _scene_rows = []
                for _scene in _selected_scenes:
                    if isinstance(_scene, dict):
                        _scene_rows.append({
                            "Scene": _scene.get("scene", ""),
                            "Status": _scene.get("status", "not specified"),
                            "Image file": _scene.get("filename", ""),
                            "Narration beat": str(_scene.get("narration_beat", ""))[:180],
                        })
                if _scene_rows:
                    st.markdown("**Scene production tracker**")
                    st.dataframe(_scene_rows, use_container_width=True, hide_index=True)
                    _scene_options = list(range(len(_selected_scenes)))
                    _scene_index = st.selectbox(
                        "Inspect scene prompt",
                        options=_scene_options,
                        format_func=lambda index: (
                            f"Scene {_selected_scenes[index].get('scene', index + 1)}"
                            if isinstance(_selected_scenes[index], dict)
                            else f"Scene {index + 1}"
                        ),
                        key=f"studio_library_scene_{_selected_project_id}",
                    )
                    _scene_detail = _selected_scenes[_scene_index]
                    if isinstance(_scene_detail, dict):
                        st.text_area(
                            "Generation prompt",
                            value=str(_scene_detail.get("prompt", "")),
                            height=180,
                            disabled=True,
                            key=f"studio_library_prompt_{_selected_project_id}_{_scene_index}",
                        )
                else:
                    st.info("This project manifest does not contain a scene plan yet.")
                _character_report = inspect_character_library(
                    _selected_manifest,
                    Path("projects") / _selected_project_id,
                )
                st.markdown("### Character Reference Manager")
                st.caption(
                    "Read-only continuity audit for registered character reference images. "
                    "Missing files are reported, never silently regenerated or overwritten."
                )
                _character_metrics = st.columns(4)
                for _column, (_label, _value) in zip(
                    _character_metrics,
                    [
                        ("Characters", _character_report["character_count"]),
                        ("References", _character_report["reference_count"]),
                        ("Missing refs", _character_report["missing_count"]),
                        ("Duplicate refs", _character_report["duplicate_count"]),
                    ],
                ):
                    with _column:
                        st.metric(_label, _value)
                if _character_report["characters"]:
                    _character_rows = []
                    for _character in _character_report["characters"]:
                        _character_rows.append({
                            "Character ID": _character["character_id"],
                            "Scenes used": _character["scene_usage"],
                            "References": _character["reference_count"],
                            "Available": _character["available_count"],
                            "Missing / invalid": _character["missing_count"],
                        })
                    st.dataframe(_character_rows, use_container_width=True, hide_index=True)
                    _character_ids = [
                        item["character_id"] for item in _character_report["characters"]
                    ]
                    _selected_character_id = st.selectbox(
                        "Inspect character references",
                        options=_character_ids,
                        key=f"studio_character_ref_{_selected_project_id}",
                    )
                    _selected_character = next(
                        item for item in _character_report["characters"]
                        if item["character_id"] == _selected_character_id
                    )
                    if _selected_character["description"]:
                        st.write(_selected_character["description"])
                    if _selected_character["continuity_notes"]:
                        st.caption(_selected_character["continuity_notes"])
                    if _selected_character["references"]:
                        st.dataframe(
                            _selected_character["references"],
                            use_container_width=True,
                            hide_index=True,
                        )
                    else:
                        st.info("No reference images are registered for this character.")
                else:
                    st.info("This project manifest does not yet contain a structured character registry.")
                st.markdown("### Multi-track Timeline Preview")
                st.caption(
                    "Read-only timing preview for Visuals, Narration, Subtitles and Music. "
                    "This is the first timeline foundation, not yet a drag-and-drop editor."
                )
                try:
                    _timeline = build_timeline_preview(
                        _selected_manifest,
                        Path("projects") / _selected_project_id,
                    )
                except TimelinePlanError as _timeline_error:
                    st.info(
                        f"Timeline preview is not available yet: {_timeline_error} "
                        "Add validated duration_seconds to each scene to build timed tracks."
                    )
                else:
                    _timeline_metrics = st.columns(3)
                    with _timeline_metrics[0]:
                        st.metric("Timeline length", f'{_timeline["duration_seconds"]:.1f}s')
                    with _timeline_metrics[1]:
                        st.metric("Timeline scenes", _timeline["scene_count"])
                    with _timeline_metrics[2]:
                        st.metric("Track clips", _timeline["clip_count"])
                    _timeline_rows = []
                    for _track in _timeline["tracks"]:
                        for _clip in _track["clips"]:
                            _timeline_rows.append({
                                "Track": _track["label"],
                                "Clip": _clip["clip"],
                                "Start (s)": _clip["start_seconds"],
                                "Duration (s)": _clip["duration_seconds"],
                                "Source / cue": _clip["source"],
                                "Asset state": _clip["asset_status"],
                            })
                    if _timeline_rows:
                        st.dataframe(_timeline_rows, use_container_width=True, hide_index=True)
                    else:
                        st.info("Timed visual scenes are ready; optional audio and subtitle lanes are empty.")
                st.caption("Asset counts reflect files currently visible in this app runtime; cloud-only assets are not counted until synced.")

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



if _app_page == "🏠 Studio":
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

                            with st.spinner(f"Creating reel {index + 1} of {clips_count}..."):                                create_clip(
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




if _app_page == "🏠 Studio":
    with studio_tab:
        st.subheader("✨ UNTRACED AI Content Studio")
        st.caption("Topic → script → Google Flow images → Gemini voice → YouTube video + Shorts")

        with st.expander("🎞️ Live Anime Canvas Preview (Ayan & Naziya)", expanded=False):
            st.caption("Interactive browser preview with walk-cycle motion, moving camera and mall background. This is a preview; final MP4 export remains on the 2D render pipeline.")
            render_anime_canvas_preview()

        topic = st.text_input(
            "Video topic",
            placeholder="Example: 7 mysterious places on Earth",
            key="studio_topic",
        )
        col_a, col_b = st.columns(2)
        with col_a:
            target_minutes = st.selectbox("Long video duration", [7, 8, 9, 10], index=1, key="studio_minutes")
        with col_b:
            script_language = st.selectbox("Script language", ["English", "Hindi", "Marathi"], key="studio_language")

        if st.button("📁 Create Studio Project", key="studio_create_project"):
            try:
                project = create_project(topic)
                st.session_state["studio_project_folder"] = project["folder"]
                st.session_state.pop("studio_generated_script", None)
                st.success(f"Project created: {project['project_id']}")
            except Exception as error:
                st.error(f"Project creation failed: {error}")

        project_folder = st.session_state.get("studio_project_folder")
        if project_folder and os.path.isdir(project_folder):
            st.info(f"Active project: {project_folder}")
            if st.session_state.pop("studio_scene_plan_notice", False):
                st.success(st.session_state.pop("studio_scene_plan_notice_value", "Script-based scene prompts updated."))
            manifest_path = os.path.join(project_folder, "project.json")
            guide_path = os.path.join(project_folder, "FLOW_IMPORT_GUIDE.md")
            import json
            with open(manifest_path, "r", encoding="utf-8") as manifest_file:
                current_manifest = json.load(manifest_file)
            current_scenes = current_manifest.get("scenes", [])
            if current_scenes:
                with open(manifest_path, "rb") as manifest_file:
                    st.download_button(
                        f"⬇️ Download {len(current_scenes)} script-based scene prompts (JSON)",
                        data=manifest_file.read(), file_name="project.json",
                        mime="application/json", key="studio_download_manifest"
                    )
            else:
                st.info("Generate or paste your script first. Scene prompts will be created from the script; there is no fixed 70-image requirement.")
            with open(guide_path, "rb") as guide_file:
                st.download_button("⬇️ Google Flow import guide", data=guide_file.read(),
                                   file_name="FLOW_IMPORT_GUIDE.md", mime="text/markdown", key="studio_download_flow_guide")

            st.markdown("### 1. Generate your video script")
            if st.button("✍️ Write full script with Gemini", key="studio_generate_script"):
                if not topic.strip():
                    st.warning("Enter the topic first.")
                else:
                    try:
                        with st.spinner("Gemini is writing your long-form narration..."):
                            generated_script = generate_video_script(
                                topic, language=script_language, target_minutes=target_minutes
                            )
                        st.session_state["studio_generated_script"] = generated_script
                        st.session_state["studio_script_text"] = generated_script
                        script_file = os.path.join(project_folder, "scripts", "narration.txt")
                        with open(script_file, "w", encoding="utf-8") as output:
                            output.write(generated_script)
                        scene_plan = build_script_scene_plan(project_folder, topic, generated_script)
                        st.session_state["studio_scene_plan_notice_value"] = (
                            f"Script generated and {len(scene_plan['scenes'])} script-based scene prompts created."
                        )
                        st.session_state["studio_scene_plan_notice"] = True
                        st.rerun()
                    except Exception as error:
                        st.error(f"Script generation failed: {error}")

            script_text = st.text_area(
                "Narration script — edit before voice generation",
                value=st.session_state.get("studio_generated_script", ""),
                height=260,
                placeholder="Generate a script above or paste your own...",
                key="studio_script_text",
            )
            if script_text.strip():
                st.caption(f"{len(script_text.split())} words")
                if st.button("🧩 Build / update scene prompts from this script", key="studio_build_scene_plan"):
                    try:
                        with st.spinner("Splitting the script into visual beats and building Flow prompts..."):
                            scene_plan = build_script_scene_plan(project_folder, topic, script_text)
                            script_file = os.path.join(project_folder, "scripts", "narration.txt")
                            with open(script_file, "w", encoding="utf-8") as output:
                                output.write(script_text)
                        st.session_state["studio_scene_plan_notice_value"] = (
                            f"Created {len(scene_plan['scenes'])} scene prompts from the current script."
                        )
                        st.session_state["studio_scene_plan_notice"] = True
                        st.rerun()
                    except Exception as error:
                        st.error(f"Scene prompt generation failed: {error}")
                with st.expander("🗂️ Plan scene backgrounds from the imported asset library", expanded=False):
                    st.caption(
                        "Matches script-derived scene keywords against approved asset packs and, only with your confirmation, "
                        "images imported from your Google Drive. Missing still images stay in the free image queue; "
                        "this does not create animation clips."
                    )
                    _include_drive_scene_assets = st.checkbox(
                        "Include images imported from my Google Drive",
                        key="studio_include_drive_scene_assets",
                    )
                    _confirm_drive_scene_rights = False
                    if _include_drive_scene_assets:
                        _confirm_drive_scene_rights = st.checkbox(
                            "I own these images or have permission for the intended commercial use",
                            key="studio_confirm_drive_scene_asset_rights",
                        )
                    if st.button("🔎 Build scene asset plan", key="studio_build_scene_asset_plan"):
                        if _include_drive_scene_assets and not _confirm_drive_scene_rights:
                            st.warning("Confirm usage rights before including private Drive images.")
                        else:
                            try:
                                with st.spinner("Matching scene backgrounds against the project asset library..."):
                                    _asset_plan = build_project_scene_asset_plan(
                                        project_folder,
                                        include_user_drive_assets=_include_drive_scene_assets,
                                        user_confirms_drive_asset_rights=_confirm_drive_scene_rights,
                                    )
                                _summary = {
                                    "Drive image matches": sum(
                                        1 for _scene in _asset_plan["resolved_scenes"]
                                        for _asset in _scene["assets"]
                                        if _asset.get("source") == "user_drive_library"
                                    ),
                                    "Approved library matches": sum(
                                        1 for _scene in _asset_plan["resolved_scenes"]
                                        for _asset in _scene["assets"]
                                        if _asset.get("source") == "licensed_bundle"
                                    ),
                                    "Free still-image requests": len(_asset_plan["flow_requests"]),
                                    "Owned-engine motion jobs": len(_asset_plan["engine_motion_jobs"]),
                                }
                                st.success("Scene asset plan saved to this project.")
                                st.json(_summary)
                            except Exception as _asset_plan_error:
                                st.error(f"Scene asset planning failed: {_asset_plan_error}")
                if st.button("📣 Generate titles, description & thumbnail prompt", key="studio_generate_metadata"):
                    try:
                        with st.spinner("Preparing YouTube and Instagram publishing pack..."):
                            metadata = generate_metadata(topic, script_text, "YouTube and Instagram")
                        metadata_path = os.path.join(project_folder, "exports", "publishing_pack.md")
                        with open(metadata_path, "w", encoding="utf-8") as output:
                            output.write(metadata)
                        st.session_state["studio_metadata_path"] = metadata_path
                        st.session_state["studio_metadata_text"] = metadata
                    except Exception as error:
                        st.error(f"Metadata generation failed: {error}")
                if st.session_state.get("studio_metadata_text"):
                    st.markdown(st.session_state["studio_metadata_text"])
                    metadata_path = st.session_state.get("studio_metadata_path")
                    if metadata_path and os.path.isfile(metadata_path):
                        with open(metadata_path, "rb") as metadata_file:
                            st.download_button("⬇️ Download publishing pack", data=metadata_file.read(),
                                               file_name="UNTRACED_publishing_pack.md", mime="text/markdown",
                                               key="studio_download_metadata")

            st.markdown("### 2. Generate images in Google Flow")
            st.write(
                "Run the UNTRACED local Flow Connector on a desktop to generate and download scene images. "
                "Import them here; when Google Drive is connected, UNTRACED saves the imported images to that account."
            )
            if st.button("☁️ Sync legacy Flow images from R2", key="studio_sync_flow_cloud"):
                if not storage_configured():
                    st.error("Legacy Flow connector sync still requires R2 credentials.")
                else:
                    try:
                        with st.spinner("Downloading the Flow manifest and scene images from R2..."):
                            sync_result = sync_flow_assets(project_folder)
                        st.session_state["studio_image_keys"] = sync_result["image_keys"]
                        st.session_state["studio_flow_sync_paths"] = sync_result["image_paths"]
                        st.success(f"Synced {sync_result['scene_count']} scene image(s) from R2.")
                    except Exception as error:
                        st.error(f"Flow cloud sync failed: {error}")

            st.caption("Optional fallback: manual image import (not required when using the connector).")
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
                    if drive_connected(st.session_state) and st.session_state.get("permission_cloud_storage_r2") == "allowed":
                        project_id = os.path.basename(project_folder)
                        try:
                            drive_ids = []
                            for index, uploaded in enumerate(flow_uploads, start=1):
                                extension = os.path.splitext(uploaded.name)[1].lower() or ".png"
                                local_image = os.path.join(image_dir, f"scene_{index:03d}{extension}")
                                drive_ids.append(drive_upload_file(
                                    local_image, f"projects/{project_id}/flow_images/{os.path.basename(local_image)}",
                                    st.session_state, _drive_config
                                ))
                            st.session_state["studio_drive_image_ids"] = drive_ids
                            st.success(f"Saved {len(drive_ids)} scene image(s) to your Google Drive.")
                        except Exception as error:
                            st.error(f"Google Drive image save failed: {error}")
                    if storage_configured():
                        project_id = os.path.basename(project_folder)
                        image_keys = []
                        for index, uploaded in enumerate(flow_uploads, start=1):
                            extension = os.path.splitext(uploaded.name)[1].lower() or ".png"
                            local_image = os.path.join(image_dir, f"scene_{index:03d}{extension}")
                            image_keys.append(upload_file(
                                local_image, f"projects/{project_id}/flow_images/{os.path.basename(local_image)}"
                            ))
                        st.session_state["studio_image_keys"] = image_keys

            st.markdown("### 3. Generate narration with Google AI Studio / Gemini")
            voice = st.selectbox("Narrator voice", ["Kore", "Charon", "Aoede", "Fenrir", "Puck"], key="studio_voice")
            voice_style = st.text_input(
                "Voice direction",
                value="Warm, clear documentary narrator. Natural pace, expressive but not exaggerated.",
                key="studio_voice_style",
            )

            st.markdown("**Optional: run script + voice on a background worker**")
            if st.button("⚙️ Queue background generation", key="studio_queue_job"):
                try:
                    job_id = enqueue_topic_job(
                        topic, script_language, target_minutes, voice, voice_style
                    )
                    st.session_state["studio_background_job_id"] = job_id
                    st.success(f"Background job queued: {job_id}")
                except Exception as error:
                    st.error(f"Background queue unavailable: {error}")

            background_job_id = st.session_state.get("studio_background_job_id")
            if background_job_id:
                if st.button("🔄 Check background job", key="studio_check_job"):
                    try:
                        job_status = get_job_status(background_job_id)
                        st.write("Job status:", str(job_status["status"]))
                        if job_status["status"] == "finished" and job_status["result"]:
                            result = job_status["result"]
                            if not storage_configured():
                                st.error("Job finished, but R2 credentials are not configured in this app.")
                            else:
                                script_path = os.path.join(project_folder, "scripts", "narration.txt")
                                audio_path = os.path.join(project_folder, "audio", "narration.wav")
                                download_file(result["script_key"], script_path)
                                download_file(result["audio_key"], audio_path)
                                script_value = open(script_path, encoding="utf-8").read()
                                st.session_state["studio_generated_script"] = script_value
                                st.session_state["studio_script_text"] = script_value
                                st.session_state["studio_audio_path"] = audio_path
                                project_id = os.path.basename(project_folder)
                                st.session_state["studio_audio_key"] = upload_file(
                                    audio_path, f"projects/{project_id}/audio/narration.wav"
                                )
                                st.success("Background script and voice downloaded from R2.")
                        elif job_status["status"] == "failed":
                            st.error(job_status["error"] or "Background job failed.")
                    except Exception as error:
                        st.error(f"Could not read background job: {error}")
            if st.button("🎙️ Generate narration", key="studio_generate_voice"):
                if not script_text.strip():
                    st.warning("Generate or paste a script first.")
                else:
                    try:
                        audio_path = os.path.join(project_folder, "audio", "narration.wav")
                        with st.spinner("Generating narration..."):
                            generate_narration(script_text, audio_path, voice=voice, style=voice_style)
                        st.session_state["studio_audio_path"] = audio_path
                        if drive_connected(st.session_state) and st.session_state.get("permission_cloud_storage_r2") == "allowed":
                            try:
                                project_id = os.path.basename(project_folder)
                                st.session_state["studio_drive_audio_id"] = drive_upload_file(
                                    audio_path, f"projects/{project_id}/audio/narration.wav",
                                    st.session_state, _drive_config
                                )
                                st.success("Narration saved to your Google Drive.")
                            except Exception as error:
                                st.error(f"Google Drive narration save failed: {error}")
                        if storage_configured():
                            project_id = os.path.basename(project_folder)
                            st.session_state["studio_audio_key"] = upload_file(
                                audio_path, f"projects/{project_id}/audio/narration.wav"
                            )
                        st.success("Narration generated.")
                    except Exception as error:
                        st.error(f"Voice generation failed: {error}")

            audio_path = st.session_state.get("studio_audio_path")
            if audio_path and os.path.isfile(audio_path):
                st.audio(audio_path)
                st.markdown("### 4. Generate subtitles")
                if st.button("💬 Create subtitles (SRT)", key="studio_make_subtitles"):
                    try:
                        srt_path = os.path.join(project_folder, "exports", "captions.srt")
                        with st.spinner("Transcribing narration with Whisper..."):
                            create_srt(audio_path, srt_path)
                        st.session_state["studio_srt_path"] = srt_path
                        st.success("Subtitles created.")
                    except Exception as error:
                        st.error(f"Subtitle generation failed: {error}")

                srt_path = st.session_state.get("studio_srt_path")
                if srt_path and os.path.isfile(srt_path):
                    with open(srt_path, "rb") as subtitle_file:
                        st.download_button("⬇️ Download subtitles (.srt)", data=subtitle_file.read(),
                                           file_name="UNTRACED_captions.srt", mime="text/plain",
                                           key="studio_download_srt")

                st.markdown("### 5. Add optional background music")
                music_upload = st.file_uploader(
                    "Upload royalty-free / licensed background music",
                    type=["mp3", "wav", "m4a", "aac"],
                    key="studio_music_upload",
                )
                music_path = None
                if music_upload is not None:
                    music_extension = os.path.splitext(music_upload.name)[1].lower() or ".mp3"
                    music_path = os.path.join(project_folder, "audio", "background_music" + music_extension)
                    with open(music_path, "wb") as music_file:
                        music_file.write(music_upload.getbuffer())
                    st.caption("Background music is mixed quietly under narration.")
                    if drive_connected(st.session_state) and st.session_state.get("permission_cloud_storage_r2") == "allowed":
                        try:
                            project_id = os.path.basename(project_folder)
                            st.session_state["studio_drive_music_id"] = drive_upload_file(
                                music_path, f"projects/{project_id}/audio/{os.path.basename(music_path)}",
                                st.session_state, _drive_config
                            )
                            st.success("Background music saved to your Google Drive.")
                        except Exception as error:
                            st.error(f"Google Drive music save failed: {error}")
                    if storage_configured():
                        project_id = os.path.basename(project_folder)
                        st.session_state["studio_music_key"] = upload_file(
                            music_path, f"projects/{project_id}/audio/{os.path.basename(music_path)}"
                        )

                st.markdown("### 6. Render YouTube video")
                if st.button("🎬 Render 16:9 YouTube video", key="studio_render_video"):
                    image_dir = os.path.join(project_folder, "flow_images")
                    _asset_handoff = {"copied": 0, "kept_existing": 0, "missing": []}
                    _asset_plan_file = os.path.join(project_folder, "scene_asset_plan.json")
                    if os.path.isfile(_asset_plan_file):
                        try:
                            _asset_handoff = prepare_scene_images_from_asset_plan(
                                project_folder, prefer_existing=True
                            )
                            if _asset_handoff["copied"]:
                                st.info(
                                    f"Added {_asset_handoff['copied']} planned library image(s) "
                                    "to the scene render inputs."
                                )
                        except Exception as _handoff_error:
                            st.error(f"Scene asset hand-off failed: {_handoff_error}")
                            st.stop()
                    with open(manifest_path, "r", encoding="utf-8") as manifest_file:
                        render_manifest = json.load(manifest_file)
                    expected_stems = {
                        os.path.splitext(str(scene.get("filename", "")))[0]
                        for scene in render_manifest.get("scenes", [])
                        if scene.get("filename")
                    }
                    image_paths = sorted(
                        os.path.join(image_dir, name)
                        for name in os.listdir(image_dir)
                        if name.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
                        and os.path.splitext(name)[0] in expected_stems
                    )
                    if not expected_stems:
                        st.warning("Build scene prompts from the current script before rendering.")
                    elif not image_paths:
                        st.warning("Import the Google Flow images for the current script-based scene list before rendering.")
                    elif len(image_paths) != len(expected_stems):
                        st.warning(f"Expected {len(expected_stems)} scene images from the script, but found {len(image_paths)}. Import the missing images before rendering.")
                    elif len(image_paths) == len(expected_stems):
                        output_path = os.path.join(project_folder, "video", "youtube_long_form.mp4")
                        try:
                            with st.spinner("Whisper is aligning scene changes to the spoken words, then FFmpeg is rendering..."):
                                ordered_scenes = sorted(
                                    render_manifest.get("scenes", []),
                                    key=lambda scene: int(scene.get("scene", 0)),
                                )
                                scene_beats = [scene.get("narration_beat", "") for scene in ordered_scenes]
                                scene_durations = scene_durations_from_whisper(
                                    audio_path, script_text, len(image_paths), scene_beats=scene_beats
                                )
                                render_slideshow(
                                    image_paths,
                                    audio_path,
                                    output_path,
                                    aspect="16:9",
                                    background_music_path=music_path,
                                    subtitle_path=srt_path if srt_path and os.path.isfile(srt_path) else None,
                                    scene_durations=scene_durations,
                                )
                            st.session_state["studio_video_path"] = output_path
                            if drive_connected(st.session_state) and st.session_state.get("permission_cloud_storage_r2") == "allowed":
                                project_id = os.path.basename(project_folder)
                                st.session_state["studio_drive_video_id"] = drive_upload_file(
                                    output_path, f"projects/{project_id}/video/youtube_long_form.mp4",
                                    st.session_state, _drive_config
                                )
                                st.success("Rendered video saved to your Google Drive.")
                            st.success("YouTube video rendered.")
                        except Exception as error:
                            st.error(f"Video rendering failed: {error}")

                st.markdown("### Optional: persistent background rendering")
                if storage_configured() and st.session_state.get("studio_image_keys") and st.session_state.get("studio_audio_key"):
                    if st.button("☁️ Queue full render on background worker", key="studio_queue_render"):
                        try:
                            project_id = os.path.basename(project_folder)
                            render_job_id = enqueue_render_job(
                                project_id,
                                st.session_state["studio_image_keys"],
                                st.session_state["studio_audio_key"],
                                music_key=st.session_state.get("studio_music_key"),
                                shorts_count=2,
                                shorts_seconds=40,
                            )
                            st.session_state["studio_render_job_id"] = render_job_id
                            st.success(f"Render job queued: {render_job_id}")
                        except Exception as error:
                            st.error(f"Could not queue background render: {error}")

                render_job_id = st.session_state.get("studio_render_job_id")
                if render_job_id and st.button("🔄 Check render job", key="studio_check_render_job"):
                    try:
                        render_status = get_job_status(render_job_id)
                        st.write("Background render status:", str(render_status["status"]))
                        if render_status["status"] == "finished" and render_status["result"]:
                            result = render_status["result"]
                            video_path = os.path.join(project_folder, "video", "youtube_long_form.mp4")
                            download_file(result["video_key"], video_path)
                            st.session_state["studio_video_path"] = video_path
                            subtitle_path = os.path.join(project_folder, "exports", "captions.srt")
                            download_file(result["subtitle_key"], subtitle_path)
                            st.session_state["studio_srt_path"] = subtitle_path
                            local_shorts = []
                            for index, key in enumerate(result["short_keys"], start=1):
                                local_path = os.path.join(project_folder, "exports", "vertical", f"short_{index:02d}.mp4")
                                os.makedirs(os.path.dirname(local_path), exist_ok=True)
                                download_file(key, local_path)
                                local_shorts.append(local_path)
                            st.session_state["studio_short_paths"] = local_shorts
                            st.success("Background render and Shorts are ready in R2.")
                        elif render_status["status"] == "failed":
                            st.error(render_status["error"] or "Background render failed.")
                    except Exception as error:
                        st.error(f"Could not check render job: {error}")

                video_path = st.session_state.get("studio_video_path")
                if video_path and os.path.isfile(video_path):
                    st.video(video_path)
                    with open(video_path, "rb") as output_file:
                        st.download_button("⬇️ Download YouTube MP4", data=output_file.read(),
                                           file_name="UNTRACED_youtube_video.mp4", mime="video/mp4",
                                           key="studio_download_video")

                    st.markdown("### 7. Publish to YouTube")
                    if st.session_state.get("youtube_oauth_token"):
                        publish_title = st.text_input(
                            "YouTube title", value=st.session_state.get("studio_youtube_title", ""),
                            max_chars=100, key="studio_youtube_title"
                        )
                        publish_description = st.text_area(
                            "YouTube description", key="studio_youtube_description", max_chars=5000
                        )
                        publish_privacy = st.selectbox(
                            "Visibility", ["private", "unlisted", "public"], index=0,
                            key="studio_youtube_privacy"
                        )
                        if st.button("⬆️ Publish rendered video", key="studio_publish_youtube"):
                            try:
                                with st.spinner("Uploading video to your connected YouTube channel..."):
                                    result = publish_video(
                                        video_path, publish_title, publish_description, publish_privacy,
                                        st.session_state, _youtube_config
                                    )
                                st.success(f"YouTube upload complete: https://youtu.be/{result['video_id']}")
                            except Exception as error:
                                st.error(f"YouTube upload failed: {error}")
                    else:
                        st.info("Connect YouTube in Settings to enable publishing. Video download remains available.")

                    st.markdown("### 7. Create AI-selected Shorts / Instagram Reels")
                    shorts_count = st.selectbox("Number of vertical clips", [1, 2, 3, 4, 5], index=1,
                                                key="studio_shorts_count")
                    shorts_length = st.selectbox("Clip length", [30, 35, 40, 45, 50, 60], index=2,
                                                 key="studio_shorts_length")
                    if st.button("📱 Generate Shorts & Reels", key="studio_generate_shorts"):
                        try:
                            shorts_dir = os.path.join(project_folder, "exports", "vertical")
                            with st.spinner("Transcribing the video and selecting strong moments..."):
                                highlight_starts = select_highlight_starts(
                                    video_path, count=shorts_count, clip_seconds=shorts_length
                                )
                            with st.spinner("Rendering vertical clips with subtitles..."):
                                paths = create_vertical_shorts(
                                    video_path,
                                    shorts_dir,
                                    count=shorts_count,
                                    clip_seconds=shorts_length,
                                    subtitle_path=srt_path if srt_path and os.path.isfile(srt_path) else None,
                                    start_times=highlight_starts,
                                )
                            st.session_state["studio_short_paths"] = paths
                            st.session_state["studio_short_starts"] = highlight_starts
                            st.session_state["studio_shorts_length"] = shorts_length
                            if drive_connected(st.session_state) and st.session_state.get("permission_cloud_storage_r2") == "allowed":
                                project_id = os.path.basename(project_folder)
                                saved_ids = []
                                for index, short_path in enumerate(paths, start=1):
                                    saved_ids.append(drive_upload_file(
                                        short_path, f"projects/{project_id}/exports/vertical/{os.path.basename(short_path)}",
                                        st.session_state, _drive_config
                                    ))
                                st.session_state["studio_drive_short_ids"] = saved_ids
                                st.success(f"Saved {len(saved_ids)} Shorts to Google Drive.")
                            st.success(f"Created {len(paths)} vertical clips.")
                        except Exception as error:
                            st.error(f"Shorts generation failed: {error}")

                    for index, clip_path in enumerate(st.session_state.get("studio_short_paths", []), start=1):
                        if os.path.isfile(clip_path):
                            st.markdown(f"**Vertical clip {index}**")
                            st.video(clip_path)
                            with open(clip_path, "rb") as clip_file:
                                st.download_button(f"⬇️ Download vertical clip {index}", data=clip_file.read(),
                                                   file_name=os.path.basename(clip_path), mime="video/mp4",
                                                   key=f"studio_download_short_{index}")

                    st.markdown("### 8. Create separate Facebook suspense teasers")
                    st.caption("These are separate clips, not copies of the YouTube Shorts / Instagram Reels. Each ends with a YouTube full-story CTA and the UNTRACED wordmark.")
                    facebook_count = st.selectbox(
                        "Facebook teaser count", [1, 2, 3, 5], index=2,
                        key="studio_facebook_teaser_count",
                    )
                    facebook_length = st.selectbox(
                        "Facebook teaser length", [20, 25, 30, 35, 40], index=1,
                        key="studio_facebook_teaser_length",
                    )
                    if st.button("🎞️ Generate Facebook suspense teasers", key="studio_generate_facebook_teasers"):
                        try:
                            existing_starts = st.session_state.get("studio_short_starts", [])
                            existing_length = int(st.session_state.get("studio_shorts_length", 40))
                            excluded = [
                                (float(start), float(start) + existing_length)
                                for start in existing_starts
                            ]
                            with st.spinner("Finding suspense moments that are different from your Shorts/Reels..."):
                                teaser_starts = select_highlight_starts(
                                    video_path, count=facebook_count,
                                    clip_seconds=facebook_length,
                                    exclude_ranges=excluded,
                                )
                            teaser_dir = os.path.join(project_folder, "exports", "facebook")
                            with st.spinner("Rendering separate Facebook teasers and YouTube CTA end cards..."):
                                teaser_paths = create_facebook_teasers(
                                    video_path, teaser_dir, count=facebook_count,
                                    clip_seconds=facebook_length,
                                    start_times=teaser_starts,
                                )
                            st.session_state["studio_facebook_teaser_paths"] = teaser_paths
                            if drive_connected(st.session_state) and st.session_state.get("permission_cloud_storage_r2") == "allowed":
                                project_id = os.path.basename(project_folder)
                                saved_ids = []
                                for teaser_path in teaser_paths:
                                    saved_ids.append(drive_upload_file(
                                        teaser_path,
                                        f"projects/{project_id}/exports/facebook/{os.path.basename(teaser_path)}",
                                        st.session_state, _drive_config,
                                    ))
                                st.session_state["studio_drive_facebook_teaser_ids"] = saved_ids
                                st.success(f"Saved {len(saved_ids)} Facebook teasers to Google Drive.")
                            st.success(f"Created {len(teaser_paths)} separate Facebook suspense teasers.")
                        except Exception as error:
                            st.error(f"Facebook teaser generation failed: {error}")

                    for index, teaser_path in enumerate(
                        st.session_state.get("studio_facebook_teaser_paths", []), start=1
                    ):
                        if os.path.isfile(teaser_path):
                            st.markdown(f"**Facebook suspense teaser {index}**")
                            st.video(teaser_path)
                            with open(teaser_path, "rb") as teaser_file:
                                st.download_button(
                                    f"⬇️ Download Facebook teaser {index}",
                                    data=teaser_file.read(),
                                    file_name=os.path.basename(teaser_path),
                                    mime="video/mp4",
                                    key=f"studio_download_facebook_teaser_{index}",
                                )
                            _fb_page_token = st.session_state.get("facebook_oauth_token") or {}
                            if _fb_page_token.get("page_id") and _fb_page_token.get("access_token"):
                                _fb_caption = st.text_area(
                                    f"Facebook suspense caption {index}",
                                    value="A story has a secret... Watch the full story on YouTube. Follow UNTRACED for more.",
                                    key=f"studio_facebook_teaser_caption_{index}",
                                )
                                if st.button(f"🚀 Publish suspense teaser {index} to Facebook", key=f"studio_publish_facebook_teaser_{index}"):
                                    try:
                                        from services.facebook import publish_reel as publish_facebook_reel
                                        with st.spinner("Uploading Facebook suspense teaser..."):
                                            _fb_result = publish_facebook_reel(
                                                teaser_path, _fb_caption,
                                                title=f"UNTRACED Suspense Teaser {index}",
                                                page_id=_fb_page_token.get("page_id"),
                                                access_token=_fb_page_token.get("access_token"),
                                            )
                                        st.success(f"Facebook accepted teaser {index}. Video ID: {_fb_result['video_id']} · Status: {_fb_result['status']}")
                                    except Exception as error:
                                        st.error(f"Facebook teaser publishing failed: {error}")
                            else:
                                st.caption("Connect a Facebook Page in Settings → Social Accounts to publish this teaser.")

                    with st.expander("🚀 Publish Shorts / Reels to YouTube + Instagram"):
                        st.caption("One rendered vertical clip can be sent to both connected platforms. The MP4 is temporarily hosted in your private R2 bucket using a time-limited signed URL, then the temporary object is deleted.")
                        _ig_connection = st.session_state.get("instagram_oauth_token") or {}
                        _yt_connected = bool(st.session_state.get("youtube_oauth_token"))
                        _ig_connected = bool(_ig_connection.get("access_token") and _ig_connection.get("user_id"))
                        st.write(f"YouTube: {'Connected' if _yt_connected else 'Not connected'} · Instagram: {'Connected' if _ig_connected else 'Not connected'}")
                        if not storage_configured():
                            st.warning("Temporary media hosting needs the existing private Cloudflare R2 storage settings. Add R2_ENDPOINT_URL, R2_BUCKET, R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY in Streamlit Secrets. No public bucket or permanent public file is required.")
                        for clip_index, clip_path in enumerate(st.session_state.get("studio_short_paths", []), start=1):
                            if not os.path.isfile(clip_path):
                                continue
                            with st.container(border=True):
                                st.markdown(f"**UNTRACED · Vertical clip {clip_index}**")
                                publish_title = st.text_input(
                                    "YouTube Shorts title",
                                    value=f"UNTRACED | Story Clip {clip_index} #Shorts",
                                    max_chars=100,
                                    key=f"studio_crosspost_title_{clip_index}",
                                )
                                publish_description = st.text_area(
                                    "YouTube description",
                                    value="Watch the full story on UNTRACED. Subscribe for more.\n\n#Shorts #UNTRACED",
                                    key=f"studio_crosspost_description_{clip_index}",
                                )
                                publish_caption = st.text_area(
                                    "Instagram Reel caption",
                                    value="A moment you won't forget. Follow @pratik.untraced for more.\n\n#UNTRACED #Reels",
                                    max_chars=2200,
                                    key=f"studio_crosspost_caption_{clip_index}",
                                )
                                target_cols = st.columns(2)
                                with target_cols[0]:
                                    send_youtube = st.checkbox(
                                        "Publish to YouTube Shorts",
                                        value=_yt_connected,
                                        disabled=not _yt_connected,
                                        key=f"studio_crosspost_yt_{clip_index}",
                                    )
                                with target_cols[1]:
                                    send_instagram = st.checkbox(
                                        "Publish to Instagram Reels",
                                        value=_ig_connected,
                                        disabled=not _ig_connected,
                                        key=f"studio_crosspost_ig_{clip_index}",
                                    )
                                if st.button(
                                    f"🚀 Publish clip {clip_index}",
                                    key=f"studio_crosspost_publish_{clip_index}",
                                    disabled=not (send_youtube or send_instagram) or (send_instagram and not storage_configured()),
                                ):
                                    temporary_key = None
                                    try:
                                        if send_instagram:
                                            with st.spinner("Uploading the clip securely for Instagram..."):
                                                temporary_url, temporary_key = upload_social_media(clip_path)
                                        if send_youtube:
                                            with st.spinner("Uploading to your connected YouTube channel..."):
                                                yt_result = publish_video(
                                                    clip_path,
                                                    publish_title,
                                                    publish_description,
                                                    "public",
                                                    st.session_state,
                                                    _youtube_config,
                                                )
                                            st.success(f"YouTube Shorts published: https://youtu.be/{yt_result['video_id']}")
                                        if send_instagram:
                                            with st.spinner("Meta is processing and publishing your Instagram Reel..."):
                                                ig_result = publish_reel(
                                                    temporary_url,
                                                    publish_caption,
                                                    ig_user_id=_ig_connection.get("user_id"),
                                                    access_token=_ig_connection.get("access_token"),
                                                    share_to_feed=True,
                                                )
                                            st.success(f"Instagram Reel published. Media ID: {ig_result['media_id']}")
                                    except Exception as error:
                                        st.error(f"Publishing stopped: {error}")
                                    finally:
                                        if temporary_key:
                                            try:
                                                delete_object(temporary_key)
                                            except Exception as cleanup_error:
                                                st.warning(f"Temporary media cleanup needs attention: {cleanup_error}")

            st.caption("This workflow generates scripts, narration, subtitles, long-form MP4s, publishing metadata and transcript-guided vertical clips. Gemini ranks transcript windows when available; heuristic ranking is the fallback. Cropping is center-framed. Google Flow images require export/import. Redis + R2 + a separate worker must be configured for durable background processing.")

    with video_analysis_tab:
        st.subheader("🎞️ Video-to-Animation Analysis")
        st.caption("Upload a source video from your iPhone. UNTRACED extracts technical metadata, sample frames and basic motion measurements before any manual reconstruction or rigging.")
        st.info("This analysis does not automatically create anime artwork, clean character cutouts, hidden background pixels or a finished animation. It creates a measurable source-video report.")
        uploaded_source = st.file_uploader(
            "Choose a source video",
            type=["mp4", "mov", "mkv", "webm"],
            key="untraced_video_analysis_upload",
            help="Use a clear source video. Large uploads may take longer to process."
        )
        sample_interval = st.select_slider(
            "Frame sampling interval",
            options=[0.25, 0.5, 1.0, 2.0, 3.0],
            value=1.0,
            format_func=lambda value: f"{value:g} sec"
        )
        if st.button("🔍 Analyze Source Video", key="untraced_run_video_analysis", type="primary", disabled=uploaded_source is None):
            try:
                with st.spinner("Reading video metadata and extracting sample frames..."):
                    analysis_root = tempfile.mkdtemp(prefix="untraced_video_analysis_")
                    source_suffix = os.path.splitext(uploaded_source.name)[1] or ".mp4"
                    source_path = os.path.join(analysis_root, "source" + source_suffix)
                    with open(source_path, "wb") as source_file:
                        source_file.write(uploaded_source.getbuffer())
                    result = analyze_video(
                        source_path,
                        os.path.join(analysis_root, "report"),
                        sample_interval_seconds=float(sample_interval),
                    )
                st.session_state["untraced_video_analysis_result"] = result
                st.session_state["untraced_video_analysis_root"] = analysis_root
                st.success("Source analysis completed. Review the extracted frames and capability report below.")
            except Exception as error:
                st.error(f"Video analysis failed: {error}")

        analysis_result = st.session_state.get("untraced_video_analysis_result")
        analysis_root = st.session_state.get("untraced_video_analysis_root")
        if analysis_result and analysis_root:
            metadata = analysis_result["metadata"]
            metric_cols = st.columns(4)
            metric_cols[0].metric("Duration", f"{metadata['duration_seconds']:.2f}s")
            metric_cols[1].metric("Resolution", f"{metadata['width']}×{metadata['height']}")
            metric_cols[2].metric("Frame rate", metadata["frame_rate"])
            metric_cols[3].metric("Sample frames", analysis_result["sampling"]["frame_count"])
            st.markdown("#### Extracted frame samples")
            frame_paths = [os.path.join(analysis_root, "report", item) for item in analysis_result["frames"]]
            if frame_paths:
                preview_cols = st.columns(min(3, len(frame_paths)))
                for index, frame_path in enumerate(frame_paths[:9]):
                    with preview_cols[index % len(preview_cols)]:
                        st.image(frame_path, caption=f"Sample {index + 1}", use_container_width=True)
            if analysis_result["frame_motion"]:
                st.markdown("#### Frame-to-frame motion difference")
                st.dataframe(analysis_result["frame_motion"], use_container_width=True)
            with open(analysis_result["manifest_path"], "rb") as manifest_file:
                st.download_button(
                    "⬇️ Download video analysis JSON",
                    data=manifest_file.read(),
                    file_name="UNTRACED_video_analysis.json",
                    mime="application/json",
                    key="untraced_download_video_analysis_json",
                )
            st.markdown("#### Reconstruction status")
            st.json(analysis_result["capabilities"])
            for limitation in analysis_result["limitations"]:
                st.caption("• " + limitation)

    st.divider()
    st.caption("UNTRACED | AI CONTENT STUDIO")



if _app_page == "⚙️ Settings":
    st.subheader("⚙️ UNTRACED Settings & Account")
    settings_tab, permissions_tab, asset_library_tab = st.tabs(["⚙️ General", "🔐 Permissions", "🎭 Asset Library"])

    with settings_tab:
        st.caption("Google Drive is the primary storage for Studio files. R2 is reserved for background jobs and the desktop Flow Connector. Secrets are never collected in this page.")

        app_url = "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app"
        redirect_uri = app_url + "/oauth2callback"
        youtube_redirect_uri = app_url + "/"
        st.markdown("### Google OAuth setup")
        st.info(
            "Google OAuth Client creation must be completed in the owner's Google Cloud account. "
            "This app cannot create credentials inside your account or read your private Cloud Console settings."
        )
        st.markdown("**Authorized redirect URI**")
        st.code(redirect_uri, language="text")
        st.markdown("**YouTube OAuth redirect URI**")
        st.code(youtube_redirect_uri, language="text")
        st.markdown("**Google Drive OAuth redirect URI**")
        st.code(_drive_config.get("redirect_uri") or youtube_redirect_uri, language="text")
        st.caption("The Drive flow reuses the redirect URI from your existing [auth] Web OAuth client unless a separate [google_drive_oauth] redirect_uri is configured. Register the exact URI shown above in that OAuth client.")
        st.markdown("**Authorized JavaScript origin**")
        st.code(app_url, language="text")
        st.markdown(
            "1. Open Google Cloud Console → Google Auth Platform → Clients.\n"
            "2. Create Client → Web application.\n"
            "3. Add the origin and redirect URI shown above.\n"
            "4. Create the client and keep its Client ID and Client Secret private.\n"
            "5. In Streamlit Community Cloud → app Settings → Secrets, add the [auth] values from "
            "docs/MASTER_LOGIN_SETUP.md. Do not paste secrets into this app or chat.\\n"
            "6. Restart the app and test Google sign-in before enabling UNTRACED_REQUIRE_LOGIN."
        )
        st.markdown("[Open Google Cloud OAuth Clients](https://console.cloud.google.com/auth/clients)")
        st.markdown("[Open Streamlit Community Cloud](https://share.streamlit.io/)")
        st.markdown("### ☁️ Primary file storage — Google Drive")
        st.info("Use Google Drive for normal Studio storage: imported images, narration, music, rendered videos and Shorts. R2 is not needed for these files.")
        if drive_connected(st.session_state):
            if st.session_state.get("google_drive_token_persistent"):
                st.success("Google Drive connected. Encrypted connection will restore automatically in future sessions.")
            else:
                st.success("Google Drive connected for this session.")
                st.warning("Automatic reconnect is not enabled yet. Configure the optional Supabase Free token store using docs/SUPABASE_DRIVE_TOKEN_SETUP.md.")
            st.caption("App-created files and explicitly selected folders are accessible through the narrow drive.file permission.")
            if st.button("🧪 Verify live Google Drive access", key="google_drive_live_verify", type="primary"):
                try:
                    with st.spinner("Checking the Google Drive API using your current authorization…"):
                        _drive_live_result = drive_verify_connection(st.session_state, _drive_config)
                    st.session_state["google_drive_live_verified"] = _drive_live_result
                    st.success("Google Drive API verified for " + _drive_live_result["email"])
                except Exception as _drive_verify_error:
                    st.session_state.pop("google_drive_live_verified", None)
                    st.error("Google Drive live verification failed: " + type(_drive_verify_error).__name__ + ": " + str(_drive_verify_error))
            _drive_live_verified = st.session_state.get("google_drive_live_verified")
            if _drive_live_verified:
                st.caption("Verified account: " + _drive_live_verified.get("email", "") + " · live Drive API check passed.")
            st.markdown("#### Select your existing asset-library folder")
            _picker_config = drive_picker_config(st.secrets)
            if _picker_config.get("api_key") and _picker_config.get("project_number"):
                try:
                    _picker_access_token = drive_get_access_token(st.session_state, _drive_config)
                    st.components.v1.html(
                        build_drive_folder_picker(
                            api_key=_picker_config["api_key"],
                            project_number=_picker_config["project_number"],
                            access_token=_picker_access_token,
                        ),
                        height=86,
                        scrolling=False,
                    )
                    _selected_folder_id = st.session_state.get("google_drive_selected_library_folder_id")
                    if _selected_folder_id:
                        st.success(
                            "Selected folder: " +
                            str(st.session_state.get("google_drive_selected_library_folder_name") or "Drive folder")
                        )
                        st.caption("Folder ID: " + str(_selected_folder_id))
                except Exception as _picker_error:
                    st.warning("Google Drive folder picker is unavailable: " + type(_picker_error).__name__)
            else:
                st.warning(
                    "Folder picker setup is still needed. Add GOOGLE_PICKER_API_KEY and "
                    "GOOGLE_CLOUD_PROJECT_NUMBER to Streamlit Secrets after enabling Google Picker API."
                )

            _selected_folder_id = st.session_state.get("google_drive_selected_library_folder_id")
            st.markdown("#### Browse assets in your selected Drive folder")
            if st.button("📂 Load assets from selected folder", key="google_drive_load_assets", disabled=not bool(_selected_folder_id)):
                try:
                    with st.spinner("Reading asset names and file details from Google Drive…"):
                        _drive_page = drive_list_folder_files(
                            str(_selected_folder_id), st.session_state, _drive_config,
                            page_size=100,
                        )
                    st.session_state["google_drive_asset_browser_files"] = _drive_page["files"]
                    st.session_state["google_drive_asset_browser_next"] = _drive_page.get("next_page_token")
                    st.session_state["google_drive_asset_browser_folder"] = str(_selected_folder_id)
                    st.session_state["google_drive_asset_browser_error"] = None
                except Exception as _asset_list_error:
                    st.session_state["google_drive_asset_browser_error"] = (
                        type(_asset_list_error).__name__ + ": " + str(_asset_list_error)
                    )
            _asset_browser_error = st.session_state.get("google_drive_asset_browser_error")
            if _asset_browser_error:
                st.error("Could not read this folder: " + _asset_browser_error)
            _browser_files = st.session_state.get("google_drive_asset_browser_files", [])
            if st.session_state.get("google_drive_asset_browser_folder") == str(_selected_folder_id or "") and _browser_files:
                st.caption(f"Showing {len(_browser_files)} files from this folder. Large folders load in pages.")
                _asset_choices = {
                    f"{item.get('name', 'Untitled')} · {str(item.get('id', ''))[-7:]}": item
                    for item in _browser_files
                }
                _selected_asset_labels = st.multiselect(
                    "Choose assets to make available to the Studio session",
                    options=list(_asset_choices.keys()),
                    default=[
                        label for label, item in _asset_choices.items()
                        if item.get("id") in {
                            x.get("id") for x in st.session_state.get("google_drive_selected_assets", [])
                        }
                    ],
                    key="google_drive_asset_multiselect",
                )
                if st.button("Use selected assets in Studio", key="google_drive_use_selected_assets"):
                    st.session_state["google_drive_selected_assets"] = [
                        {
                            "id": _asset_choices[label]["id"],
                            "name": _asset_choices[label].get("name", ""),
                            "mimeType": _asset_choices[label].get("mimeType", ""),
                            "webViewLink": _asset_choices[label].get("webViewLink", ""),
                            "size": _asset_choices[label].get("size", ""),
                        }
                        for label in _selected_asset_labels
                    ]
                    st.success(f"{len(_selected_asset_labels)} asset(s) selected for this Studio session.")

                _selected_drive_assets = st.session_state.get("google_drive_selected_assets", [])
                _active_asset_project = st.session_state.get("studio_project_folder")
                _import_disabled = (
                    not drive_connected(st.session_state)
                    or not _selected_drive_assets
                    or not _active_asset_project
                    or not os.path.isfile(os.path.join(str(_active_asset_project), "project.json"))
                )
                if st.button(
                    "⬇️ Download selected images into active project",
                    key="google_drive_import_assets_to_project",
                    type="primary",
                    disabled=_import_disabled,
                    help="Imports up to 30 selected PNG/JPG/WebP/GIF images (25 MB each, 100 MB per batch).",
                ):
                    try:
                        with st.spinner("Downloading, validating and staging selected Drive images in this project…"):
                            _import_result = import_drive_assets_to_project(
                                _selected_drive_assets, str(_active_asset_project),
                                st.session_state, _drive_config,
                            )
                        st.session_state["google_drive_project_imported_assets"] = _import_result["imported"]
                        st.success(
                            f"Imported {len(_import_result['imported'])} image(s) into "
                            f"{Path(_active_asset_project).name}/assets/drive_library. "
                            f"Project library total: {_import_result['total_assets']}."
                        )
                        if _import_result["skipped"]:
                            st.warning(
                                f"Skipped {len(_import_result['skipped'])} item(s): "
                                + ", ".join(
                                    f"{item['name']} ({item['reason']})"
                                    for item in _import_result["skipped"][:8]
                                )
                            )
                    except Exception as _drive_import_error:
                        st.error(
                            "Drive asset import failed safely: "
                            + type(_drive_import_error).__name__ + ": " + str(_drive_import_error)
                        )
                if not _active_asset_project:
                    st.caption("Create or open a Studio project first to download these assets into it.")
                _project_imported = st.session_state.get("google_drive_project_imported_assets", [])
                if _project_imported and _active_asset_project:
                    st.markdown("##### Imported asset previews")
                    _preview_columns = st.columns(min(3, len(_project_imported)))
                    for _preview_index, _preview_asset in enumerate(_project_imported[:9]):
                        _preview_path = Path(_active_asset_project) / _preview_asset["local_path"]
                        if _preview_path.is_file():
                            with _preview_columns[_preview_index % len(_preview_columns)]:
                                st.image(str(_preview_path), caption=_preview_asset["name"], use_container_width=True)
                                st.caption(
                                    f"{_preview_asset['role']} · "
                                    f"{_preview_asset['width']}×{_preview_asset['height']}"
                                )
                _selected_assets_count = len(st.session_state.get("google_drive_selected_assets", []))
                if _selected_assets_count:
                    st.caption(f"{_selected_assets_count} asset(s) currently selected for Studio.")
                st.dataframe(
                    [
                        {
                            "Asset": item.get("name", ""),
                            "Type": item.get("mimeType", "").replace("application/", ""),
                            "Size (bytes)": item.get("size", ""),
                            "Modified": item.get("modifiedTime", ""),
                        }
                        for item in _browser_files
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
                if st.session_state.get("google_drive_asset_browser_next"):
                    if st.button("Load next 100 files", key="google_drive_asset_next_page"):
                        try:
                            _next_page = drive_list_folder_files(
                                str(_selected_folder_id), st.session_state, _drive_config,
                                page_token=st.session_state["google_drive_asset_browser_next"],
                                page_size=100,
                            )
                            st.session_state["google_drive_asset_browser_files"] = (
                                _browser_files + _next_page["files"]
                            )
                            st.session_state["google_drive_asset_browser_next"] = _next_page.get("next_page_token")
                            st.rerun()
                        except Exception as _next_page_error:
                            st.error("Could not load the next page: " + type(_next_page_error).__name__)
            elif st.session_state.get("google_drive_asset_browser_folder") == str(_selected_folder_id or ""):
                st.info("No files found in this folder, or the folder is empty.")

            if st.button("Disconnect Google Drive", key="google_drive_disconnect"):
                drive_disconnect(st.session_state)
                st.rerun()
        else:
            st.caption("Connect the Gmail account you want UNTRACED to use for file storage.")
            if not drive_oauth_configured(_drive_config):
                st.warning("Drive OAuth client is not configured. Add client_id and client_secret in [auth] or [google_drive_oauth] Streamlit Secrets.")
            else:
                st.caption("Drive consent uses the app root URL as its callback. Confirm this exact URI is listed under Authorized redirect URIs in your Google Web OAuth client:")
                st.code(_drive_config["redirect_uri"], language="text")
            if st.button("Connect Google Drive", key="google_drive_connect", type="primary", disabled=not drive_oauth_configured(_drive_config)):
                st.session_state["google_drive_oauth_url"] = drive_authorization_url(_drive_config, st.session_state)
            if st.session_state.get("google_drive_oauth_url"):
                st.link_button("Continue with Google Drive permission", st.session_state["google_drive_oauth_url"], use_container_width=True)
        st.caption("With the optional encrypted Supabase backend configured, Drive restores automatically for the same signed-in account. Without it, the connection is session-only. Background worker jobs and the desktop Flow Connector still use legacy R2.")

        st.markdown("### YouTube publishing connection")
        if st.session_state.get("youtube_oauth_token"):
            st.success("YouTube connected. Saved connection is restored automatically when encrypted storage is configured.")
            if st.button("Disconnect YouTube", key="youtube_disconnect"):
                st.session_state.pop("youtube_oauth_token", None)
                from services.oauth_token_store import delete_oauth_token
                delete_oauth_token("youtube")
                st.rerun()
        else:
            st.caption("Allow YouTube publishing in Settings → Permissions to enable the separate Google consent flow.")
            if not oauth_configured(_youtube_config):
                st.warning("YouTube OAuth is not configured yet. Add the required private app settings first.")

        st.markdown("### Instagram + Facebook Page publishing — Meta Login")
        _meta_instagram_config = meta_instagram_config(st.secrets)
        _ig_connection = st.session_state.get("instagram_oauth_token") or {}
        _fb_connection = st.session_state.get("facebook_oauth_token") or {}
        if _fb_connection.get("access_token") and _fb_connection.get("page_id"):
            st.success(f"Facebook Page connected: {_fb_connection.get('page_name', 'Page')} · Reels publishing ready")
            if st.button("Disconnect Facebook Page", key="meta_facebook_disconnect"):
                st.session_state.pop("facebook_oauth_token", None)
                from services.oauth_token_store import delete_oauth_token
                delete_oauth_token("facebook")
                st.rerun()
        elif st.session_state.get("facebook_page_options"):
            _page_options = st.session_state["facebook_page_options"]
            _page_labels = {f"{p['name']} · {p['id']}": p for p in _page_options}
            _page_choice = st.selectbox("Choose Facebook Page", list(_page_labels), key="meta_facebook_page_choice")
            if st.button("Connect selected Facebook Page", key="meta_facebook_page_save"):
                _page = _page_labels[_page_choice]
                _fb_token = {"access_token": _page["access_token"], "page_id": _page["id"],
                             "page_name": _page["name"], "tasks": _page.get("tasks", [])}
                st.session_state["facebook_oauth_token"] = _fb_token
                st.session_state.pop("facebook_page_options", None)
                from services.oauth_token_store import save_oauth_token
                _persisted = save_oauth_token("facebook", _fb_token)
                st.success("Facebook Page connected." if _persisted else "Facebook Page connected for this session. Connect Google Drive and configure OAUTH_TOKEN_ENCRYPTION_KEY to persist it.")
                st.rerun()
        if _ig_connection.get("access_token") and _ig_connection.get("user_id"):
            st.success(f"Instagram connected: @{_ig_connection.get('username', 'professional account')} · {_ig_connection.get('account_type', 'Professional')}")
            if st.button("Disconnect Instagram", key="meta_instagram_disconnect"):
                st.session_state.pop("instagram_oauth_token", None)
                from services.oauth_token_store import delete_oauth_token
                delete_oauth_token("instagram")
                st.rerun()

        _ig_options = st.session_state.get("instagram_account_options") or []
        if _ig_options:
            st.markdown("#### Search and select an Instagram account")
            _ig_search = st.text_input(
                "Search Instagram username or Facebook Page",
                placeholder="Type username or Page name",
                key="meta_instagram_account_search",
            ).strip().lower()
            _ig_matches = [
                item for item in _ig_options
                if _ig_search in item.get("username", "").lower()
                or _ig_search in item.get("page_name", "").lower()
            ]
            if _ig_matches:
                _ig_labels = {
                    f"@{item['username']} · {item.get('page_name') or 'Linked Page'} · {item['user_id']}": item
                    for item in _ig_matches
                }
                _ig_choice = st.selectbox(
                    "Instagram accounts found by Meta",
                    list(_ig_labels),
                    key="meta_instagram_account_choice",
                )
                if st.button("➕ Add selected Instagram account", key="meta_instagram_account_save", type="primary"):
                    _selected_ig = _ig_labels[_ig_choice]
                    from services.oauth_token_store import save_oauth_token
                    _persisted_ig = save_oauth_token("instagram", _selected_ig)
                    st.session_state["instagram_oauth_token"] = _selected_ig
                    st.session_state.pop("instagram_account_options", None)
                    st.success(
                        f"Instagram @{_selected_ig['username']} connected."
                        if _persisted_ig else
                        f"Instagram @{_selected_ig['username']} connected for this session."
                    )
                    st.rerun()
            else:
                st.info("No matching account in the Meta accounts returned. Try another search or refresh Meta access.")

        if not (_fb_connection.get("page_id") and _ig_connection.get("user_id")):
            st.write("Connect with Meta to find Instagram Professional accounts linked to your Facebook Pages.")
        if not meta_instagram_oauth_configured(_meta_instagram_config):
            st.warning("Meta OAuth setup is not complete. Add the private app settings shown below in Streamlit Community Cloud → App → Settings → Secrets.")
        _meta_action_cols = st.columns(2)
        with _meta_action_cols[0]:
            if st.button(
                "🔄 Refresh Accounts",
                key="meta_instagram_refresh_accounts",
                disabled=not meta_instagram_oauth_configured(_meta_instagram_config),
                use_container_width=True,
            ):
                st.session_state["meta_instagram_oauth_url"] = meta_instagram_authorization_url(
                    _meta_instagram_config, st.session_state
                )
        with _meta_action_cols[1]:
            if st.button(
                "➕ Add Instagram Account",
                key="meta_instagram_add_account",
                disabled=not meta_instagram_oauth_configured(_meta_instagram_config),
                use_container_width=True,
            ):
                st.session_state["meta_instagram_oauth_url"] = meta_instagram_authorization_url(
                    _meta_instagram_config, st.session_state
                )
        if st.session_state.get("meta_instagram_oauth_url"):
            st.link_button("Continue with Meta permissions", st.session_state["meta_instagram_oauth_url"], use_container_width=True)
        from services.oauth_token_store import persistence_ready
        if persistence_ready():
            st.success("Encrypted account-token storage is ready. Connections are restored automatically for this signed-in account.")
        else:
            st.warning("Connect Google Drive and configure OAUTH_TOKEN_ENCRYPTION_KEY in Streamlit Secrets to save social connections as encrypted records in your private Drive folder.")
        st.caption("Facebook Page Reels upload local MP4 files. Instagram Reels requires a public HTTPS video URL. Meta may require reconnection if access is revoked or expires.")
        st.code("""[meta_instagram]
app_id = "your-meta-app-id"
app_secret = "your-meta-app-secret"
config_id = "your-facebook-login-for-business-configuration-id"
redirect_uri = "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app/"
graph_version = "v27.0" """, language="toml")
        st.markdown("[Open Meta for Developers](https://developers.facebook.com/)")

        st.markdown("### 🔗 Social Account Link & Verify")
        st.write(
            "Paste your public profile links. UNTRACED checks the YouTube channel through the YouTube Data API "
            "and checks Instagram against your connected Meta professional account when credentials are configured. "
            "A valid public URL alone does not grant publishing permission."
        )
        youtube_profile_url = st.text_input(
            "YouTube channel URL",
            value=st.session_state.get("social_youtube_profile_url", "https://youtube.com/@pratikuntraced"),
            placeholder="https://youtube.com/@yourhandle",
            key="social_youtube_profile_url_input",
        )
        if st.button("🔎 Verify YouTube channel", key="social_verify_youtube"):
            try:
                with st.spinner("Looking up the public YouTube channel..."):
                    result = verify_youtube_channel_url(youtube_profile_url, st.secrets)
                st.session_state["social_youtube_verified"] = result
                st.session_state["social_youtube_profile_url"] = youtube_profile_url.strip()
                from services.oauth_token_store import save_verification
                save_verification("youtube", {
                    "profile_url": youtube_profile_url.strip(),
                    "result": result,
                })
                st.success(
                    f"Channel verified: {result['title']} · {result['channel_id']}"
                )
            except Exception as error:
                st.session_state.pop("social_youtube_verified", None)
                st.session_state.pop("social_youtube_profile_url", None)
                from services.oauth_token_store import delete_verification
                delete_verification("youtube")
                st.error(f"YouTube verification failed: {error}")
        if st.session_state.get("social_youtube_verified"):
            verified = st.session_state["social_youtube_verified"]
            st.caption(f"Verified public channel URL: {verified['canonical_url']}")

        instagram_profile_url = st.text_input(
            "Instagram profile URL",
            value=st.session_state.get("social_instagram_profile_url", "https://instagram.com/pratik.untraced/"),
            placeholder="https://instagram.com/yourhandle/",
            key="social_instagram_profile_url_input",
        )
        if st.button("🔎 Verify Instagram profile", key="social_verify_instagram"):
            try:
                with st.spinner("Checking the Instagram profile against Meta..."):
                    _ig_connection = st.session_state.get("instagram_oauth_token") or {}
                    result = verify_instagram_profile_url(
                        instagram_profile_url,
                        st.secrets,
                        user_id=_ig_connection.get("user_id"),
                        access_token=_ig_connection.get("access_token"),
                    )
                result["profile_url"] = instagram_profile_url.strip()
                st.session_state["social_instagram_verified"] = result
                st.session_state["social_instagram_profile_url"] = instagram_profile_url.strip()
                from services.oauth_token_store import save_verification
                save_verification("instagram", {
                    "profile_url": instagram_profile_url.strip(),
                    "result": result,
                })
            except Exception as error:
                st.session_state.pop("social_instagram_verified", None)
                st.session_state.pop("social_instagram_profile_url", None)
                from services.oauth_token_store import delete_verification
                delete_verification("instagram")
                st.error(f"Instagram verification failed: {error}")

        ig_result = st.session_state.get("social_instagram_verified")
        if ig_result and ig_result.get("profile_url") == instagram_profile_url.strip():
            if ig_result.get("verified"):
                st.success(
                    f"🟢 Instagram link verified and Meta ownership confirmed: "
                    f"@{ig_result['username']} · {ig_result['account_type']}"
                )
                st.caption("This Instagram profile is connected and verified.")
            else:
                st.success(f"🟢 Instagram profile link is valid: @{ig_result['username']}")
                st.warning("Meta ownership is not verified yet. Connect the same Instagram Professional account below.")
                _ig_connection = st.session_state.get("instagram_oauth_token") or {}
                if _ig_connection.get("access_token") and _ig_connection.get("user_id"):
                    st.info("Meta login is connected. Tap Verify Instagram profile again to confirm this profile matches.")
                elif meta_instagram_oauth_configured(_meta_instagram_config):
                    if st.button(
                        "🔐 Connect with Meta",
                        key="social_verify_instagram_connect",
                        type="primary",
                        use_container_width=True,
                    ):
                        st.session_state["meta_instagram_oauth_url"] = (
                            meta_instagram_authorization_url(
                                _meta_instagram_config, st.session_state
                            )
                        )
                    if st.session_state.get("meta_instagram_oauth_url"):
                        st.link_button(
                            "Continue with Meta Instagram permission",
                            st.session_state["meta_instagram_oauth_url"],
                            use_container_width=True,
                        )
                else:
                    st.error(
                        "Meta Unified Login settings are incomplete. "
                        "Check the [meta_instagram] block in Streamlit Secrets."
                    )

        if st.session_state.get("youtube_oauth_token"):
            st.success("YouTube OAuth permission is active in this app session.")
        elif oauth_configured(_youtube_config):
            if st.button("🔐 Connect YouTube publishing", key="social_connect_youtube", type="primary"):
                st.session_state["youtube_oauth_consent_url"] = authorization_url(
                    _youtube_config, st.session_state
                )
            if st.session_state.get("youtube_oauth_consent_url"):
                st.link_button(
                    "Continue with Google permission",
                    st.session_state["youtube_oauth_consent_url"],
                    use_container_width=True,
                )
        else:
            st.info("YouTube channel URL can be verified publicly; publishing still needs Google OAuth setup.")

        st.markdown("### Gemini API setup")
        st.write("Add these values only in Streamlit Community Cloud → App → Settings → Secrets. Never paste them into chat or GitHub. Google Drive uses the existing Web OAuth client unless a separate Drive client is configured.")
        st.code("""GOOGLE_API_KEY = "your-Google-AI-Studio-key"

[auth]
# Existing Google Web OAuth client settings stay here.
client_id = "your-client-id"
client_secret = "your-client-secret"
redirect_uri = "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app/oauth2callback"
cookie_secret = "your-cookie-secret"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"

[google_drive_oauth]
# Optional: use a separate Web OAuth client; root redirect URI must be authorized.
client_id = "your-drive-client-id"
client_secret = "your-drive-client-secret"
redirect_uri = "https://untraced-ai-clipper-ceyr6wzur8vijldxauysqe.streamlit.app/"

# Legacy R2 keys are only needed for the desktop Flow connector and background worker.
""", language="toml")
        st.markdown("[Open Google AI Studio API keys](https://aistudio.google.com/app/apikey) · [Open Cloudflare R2](https://dash.cloudflare.com/)")
        st.markdown("### Google Flow local connector")
        st.write("Flow automation runs on a computer with Node.js 20+ and desktop Google Chrome. It cannot run inside Streamlit Cloud or iPhone Chrome because it must control your own signed-in desktop Chrome session.")
        st.code("""npm install -g @swissmarley/gflow-cli
gflow auth login
gflow doctor
python tools/flow_connector.py /path/to/project.json --profile default""", language="bash")
        st.caption("Legacy limitation: the desktop Flow connector still uploads generated images to the old R2 storage path. It has not yet been migrated to each user’s Google Drive.")

        st.markdown("### Current connection readiness")
        for item in integration_status():
            status = item["status"]
            if status in ("Signed in", "Configured"):
                st.success(f"{item['service']}: {status}")
            else:
                st.warning(f"{item['service']}: {status}")
            st.caption(item["detail"])
        st.warning(
            "For security, this page does not accept or store OAuth Client Secrets. "
            "Add them only in Streamlit's private Secrets settings."
        )

    with permissions_tab:
        st.caption("Tap a permission row to view its current status and change it. Changes take effect immediately in this session.")
        if st.session_state.get("permission_choices_persistent", False):
            st.success("Permission choices are saved in the configured private backend.")
        else:
            st.info("Choices are session-only at present. Google Drive file storage does not yet persist permission settings across fresh sessions.")

        permission_items = [
            ("YouTube publishing", "permission_youtube_publishing",
             "Allow UNTRACED to publish finished videos to your YouTube channel."),
            ("Gemini AI", "permission_gemini_ai",
             "Allow UNTRACED to use Gemini for scripts, narration and metadata."),
            ("Google Drive storage", "permission_cloud_storage_r2",
             "Allow UNTRACED to save project images, audio, rendered videos and Shorts to your connected Drive."),
            ("Google Flow", "permission_google_flow",
             "Allow UNTRACED to use your own signed-in Flow browser session for scene images."),
        ]
        status_labels = {"allowed": "🟢 Allowed", "denied": "🔴 Denied", "pending": "🟡 Not decided"}
        for service_name, state_key, description in permission_items:
            current = st.session_state.get(state_key, "pending")
            with st.expander(f"{service_name}  ·  {status_labels.get(current, '🟡 Not decided')}", expanded=False):
                st.write(description)
                allow_col, deny_col = st.columns(2)
                with allow_col:
                    if st.button("Allow", key=f"settings_{state_key}_allow", type="primary", use_container_width=True):
                        save_permission_choice(st.session_state, state_key, "allowed")
                        if state_key == "permission_youtube_publishing":
                            if oauth_configured(_youtube_config):
                                st.session_state["youtube_oauth_consent_url"] = authorization_url(_youtube_config, st.session_state)
                            else:
                                st.session_state["youtube_oauth_setup_needed"] = True
                        st.session_state["show_permission_centre"] = False
                        st.rerun()
                with deny_col:
                    if st.button("Deny", key=f"settings_{state_key}_deny", use_container_width=True):
                        save_permission_choice(st.session_state, state_key, "denied")
                        if state_key == "permission_youtube_publishing":
                            st.session_state.pop("youtube_oauth_consent_url", None)
                            st.session_state.pop("youtube_oauth_setup_needed", None)
                        st.session_state["show_permission_centre"] = False
                        st.rerun()

        if st.session_state.get("youtube_oauth_consent_url"):
            st.info("You allowed YouTube publishing. Complete Google's separate YouTube consent to connect your channel.")
            st.link_button(
                "Continue with Google YouTube permission",
                st.session_state["youtube_oauth_consent_url"],
                type="primary",
                use_container_width=True,
            )
        elif st.session_state.get("youtube_oauth_setup_needed"):
            st.warning("YouTube publishing is allowed in UNTRACED, but its separate OAuth client still needs setup in General settings.")

        if st.session_state.get("permission_store_error"):
            st.caption("Permission storage diagnostic: " + st.session_state["permission_store_error"])

        st.markdown("### Permission policy")
        for item in permission_policy():
            with st.expander(f"{item['service']} — access policy", expanded=False):
                st.markdown(f"**Access needed:** {item['access']}")
                st.markdown(f"**When it is needed:** {item['when']}")
                st.markdown(f"**If permission/access is unavailable:** {item['fallback']}")
        st.caption("No extra Google permissions are requested by master Gmail sign-in. Paid services are never enabled or purchased without your explicit approval.")

    with asset_library_tab:
        st.markdown("### 🎭 Private 2D Asset Library")
        st.write(
            "Import a public character/2D art pack from its source page. "
            "Only packs with an explicit, supported commercial-use license and a public ZIP are accepted."
        )
        st.info(
            "Imported files are saved to your private Google Drive under "
            "UNTRACED_ASSET_VAULT/quarantine. License approval is not visual QC: "
            "check that the pack is cinematic anime art (not game sprites) and that its "
            "layers/rigs suit your story before promoting it for production."
        )
        if drive_connected(st.session_state):
            st.success("Google Drive is connected in this app session.")
        else:
            st.warning("Connect Google Drive first in Settings → General.")
        asset_pack_url = st.text_input(
            "Public asset pack page URL",
            placeholder="https://…",
            key="private_asset_pack_url",
        )
        if st.button(
            "⬇️ Import pack to private Drive",
            key="private_asset_pack_import",
            type="primary",
            disabled=not drive_connected(st.session_state) or not asset_pack_url.strip(),
            use_container_width=True,
        ):
            try:
                with st.spinner("Checking license, downloading and uploading pack to your private Drive…"):
                    result = import_pack_to_drive(asset_pack_url, st.session_state, _drive_config)
                st.success(
                    f"Uploaded {result['files_uploaded']} files · {result['license_id']} · "
                    f"Pack: {result['title']}"
                )
                st.caption(
                    "Saved in UNTRACED_ASSET_VAULT/quarantine. "
                    "Visual/rig QC is still required before production reuse."
                )
                if result.get("attribution_required"):
                    st.warning("Attribution required: " + result.get("attribution_text", ""))
            except Exception as error:
                st.error(f"Asset import stopped safely: {type(error).__name__}: {error}")
        st.caption(
            "No OAuth token is sent to GitHub Actions. Import runs in this signed-in app session. "
            "No R2, paid service, or Colab dependency is used."
        )

        st.divider()
        st.markdown("#### 🌐 Openverse CC0 Image Collector")
        st.write(
            "Search openly licensed images and save a small, source-tracked set to your private Drive. "
            "Only CC0 results are imported; every result stays in quarantine until its original source "
            "and visual suitability are checked."
        )
        openverse_query = st.text_input(
            "Search reusable backgrounds / props",
            placeholder="e.g. ancient Indian temple, forest path, classroom interior",
            key="openverse_asset_query",
        )
        if st.button(
            "🔎 Search and save up to 5 CC0 images to Drive",
            key="openverse_asset_import",
            type="primary",
            disabled=not drive_connected(st.session_state) or not openverse_query.strip(),
            use_container_width=True,
        ):
            try:
                with st.spinner("Searching Openverse, validating image files and saving to private Drive quarantine…"):
                    result = import_openverse_to_drive(
                        openverse_query, st.session_state, _drive_config, max_items=5
                    )
                if result["uploaded"]:
                    st.success(
                        f"Saved {result['uploaded']} CC0 image(s) to private Drive quarantine. "
                        f"Skipped/failed: {result['failed']}."
                    )
                    st.caption("Drive folder ID: " + result["drive_folder_id"])
                else:
                    st.warning("No images passed the CC0, file-format and safety checks.")
                if result.get("failures"):
                    with st.expander("Import review details"):
                        st.json(result["failures"])
            except Exception as error:
                st.error(f"Openverse import stopped safely: {type(error).__name__}: {error}")
        st.caption(
            "Openverse is a discovery index, not a legal guarantee. Verify each original source page. "
            "Only manually approved assets may be promoted from quarantine into the production library."
        )

        if st.button(
            "🧰 Build starter library (5 themes · up to 15 images)",
            key="openverse_asset_seed",
            disabled=not drive_connected(st.session_state),
            use_container_width=True,
        ):
            try:
                with st.spinner("Collecting CC0 candidates for temples, libraries, forests, villages and classrooms…"):
                    seeded = seed_openverse_starter_library(st.session_state, _drive_config)
                st.success(
                    f"Starter collection finished: {seeded['uploaded']} images saved to private Drive quarantine "
                    f"({seeded['failed']} skipped/failed)."
                )
                with st.expander("Starter collection details"):
                    for collection in seeded["collections"]:
                        st.write(
                            f"{collection['query']}: {collection['uploaded']} saved, "
                            f"{collection['failed']} skipped/failed"
                        )
            except Exception as error:
                st.error(f"Starter collection stopped safely: {type(error).__name__}: {error}")
