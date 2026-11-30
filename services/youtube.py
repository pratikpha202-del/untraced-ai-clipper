
import os
import subprocess
import yt_dlp

# Disable yt-dlp plugins, including BGUTIL.
# This follows the yt-dlp maintainer's recommendation
# for the reported mweb + BGUTIL 403 issue.
os.environ["YTDLP_NO_PLUGINS"] = "1"


def ensure_deno():
    deno_folder = os.path.expanduser("~/.deno")
    deno_path = os.path.join(deno_folder, "bin", "deno")

    if not os.path.exists(deno_path):
        env = os.environ.copy()
        env["DENO_INSTALL"] = deno_folder

        subprocess.run(
            ["sh", "-c", "curl -fsSL https://deno.land/install.sh | sh"],
            check=True,
            env=env
        )

    if not os.path.exists(deno_path):
        raise RuntimeError("Deno installation failed.")

    os.environ["PATH"] = (
        os.path.dirname(deno_path)
        + os.pathsep
        + os.environ.get("PATH", "")
    )


def get_video_info(url):
    ensure_deno()

    options = {
        "quiet": True,
        "skip_download": True,
        "noplaylist": True,
        "source_address": "0.0.0.0"
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)


def download_video(url, output_folder="downloads"):
    ensure_deno()

    os.makedirs(output_folder, exist_ok=True)

    options = {
        "format": "best",
        "outtmpl": os.path.join(
            output_folder,
            "%(title).80s.%(ext)s"
        ),
        "quiet": False,
        "verbose": True,
        "noplaylist": True,
        "retries": 5,
        "fragment_retries": 5,
        "extractor_retries": 3,
        "source_address": "0.0.0.0"
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        return ydl.prepare_filename(info)
