
import os
import yt_dlp
import shutil
import subprocess


def ensure_deno():
    if shutil.which("deno"):
        return

    deno_folder = os.path.expanduser("~/.deno")
    env = os.environ.copy()
    env["DENO_INSTALL"] = deno_folder

    subprocess.run(
        ["sh", "-c", "curl -fsSL https://deno.land/install.sh | sh"],
        check=True,
        env=env
    )

    os.environ["PATH"] = (
        os.path.join(deno_folder, "bin")
        + os.pathsep
        + os.environ.get("PATH", "")
    )


def get_video_info(url):
    options = {
        "quiet": True,
        "skip_download": True,
        "noplaylist": True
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
        "quiet": True,
        "noplaylist": True,
        "retries": 5,
        "fragment_retries": 5
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        return ydl.prepare_filename(info)
