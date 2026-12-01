"""YouTube metadata/download service with explicit PO-token provider configuration.

A PO token can help with YouTube bot checks, but it cannot guarantee downloads
from a datacenter IP that YouTube blocks. Configure BGUTIL_BASE_URL only when
a matching bgutil provider service is actually running.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import yt_dlp


def _secret(name: str) -> str | None:
    value = os.getenv(name)
    if value:
        return value
    try:
        import streamlit as st
        return st.secrets.get(name)
    except Exception:
        return None


def ensure_deno() -> str:
    deno_folder = os.path.expanduser("~/.deno")
    deno_path = os.path.join(deno_folder, "bin", "deno")
    if not os.path.exists(deno_path):
        env = os.environ.copy()
        env["DENO_INSTALL"] = deno_folder
        subprocess.run(
            ["sh", "-c", "curl -fsSL https://deno.land/install.sh | sh"],
            check=True, env=env, timeout=180,
        )
    if not os.path.exists(deno_path):
        raise RuntimeError("Deno installation failed.")
    os.environ["PATH"] = os.path.dirname(deno_path) + os.pathsep + os.environ.get("PATH", "")
    return deno_path


def get_video_info(url: str) -> dict:
    ensure_deno()
    options = {
        "quiet": True,
        "skip_download": True,
        "noplaylist": True,
        "source_address": "0.0.0.0",
    }
    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)


def _download_options(output_folder: str, player_client: str, bgutil_url: str | None) -> dict:
    options = {
        "format": "bestvideo*+bestaudio/best",
        "merge_output_format": "mp4",
        "outtmpl": os.path.join(output_folder, "%(title).80s.%(ext)s"),
        "quiet": False,
        "verbose": True,
        "noplaylist": True,
        "retries": 5,
        "fragment_retries": 5,
        "extractor_retries": 3,
        "source_address": "0.0.0.0",
        "extractor_args": {
            "youtube": {"player_client": [player_client]},
        },
    }
    if bgutil_url:
        # The bgutil plugin must be enabled and the matching HTTP provider
        # must be reachable from this process.
        options["extractor_args"]["youtubepot-bgutilhttp"] = {
            "base_url": [bgutil_url.rstrip("/")],
        }
    return options


def download_video(url: str, output_folder: str = "downloads") -> str:
    ensure_deno()
    os.makedirs(output_folder, exist_ok=True)
    bgutil_url = _secret("BGUTIL_BASE_URL")

    attempts = [("web_safari", None)]
    if bgutil_url:
        attempts.append(("mweb", bgutil_url))

    errors = []
    for player_client, provider_url in attempts:
        try:
            options = _download_options(output_folder, player_client, provider_url)
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=True)
                requested = info.get("requested_downloads") or []
                for item in requested:
                    filepath = item.get("filepath")
                    if filepath and os.path.isfile(filepath):
                        return filepath
                filepath = info.get("filepath") or ydl.prepare_filename(info)
                if os.path.isfile(filepath):
                    return filepath
                # yt-dlp may merge to mp4 after prepare_filename has been computed.
                candidate = Path(filepath).with_suffix(".mp4")
                if candidate.is_file():
                    return str(candidate)
                raise RuntimeError("yt-dlp completed but the output file path could not be resolved.")
        except Exception as error:
            errors.append(f"{player_client}: {type(error).__name__}: {error}")
            if player_client == "web_safari" and not bgutil_url:
                break

    details = "\n".join(errors)
    if not bgutil_url:
        raise RuntimeError(
            "YouTube download failed with the web_safari client. If this is a PO-token "
            "or bot-check restriction, deploy the bgutil provider service and set "
            "BGUTIL_BASE_URL in Streamlit Secrets. A PO token still cannot guarantee "
            "success if YouTube blocks the hosting IP.\n" + details
        )
    raise RuntimeError("YouTube download failed with all configured clients.\n" + details)
