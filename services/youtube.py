
import os
import yt_dlp
import shutil
import subprocess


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

    os.environ["PATH"] = (
        os.path.dirname(deno_path)
        + os.pathsep
        + os.environ.get("PATH", "")
    )

    provider_folder = os.path.expanduser(
        "~/bgutil-ytdlp-pot-provider"
    )
    server_folder = os.path.join(provider_folder, "server")

    if not os.path.isdir(server_folder):
        subprocess.run(
            [
                "git", "clone",
                "--single-branch",
                "--branch", "2.0.2",
                "https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git",
                provider_folder
            ],
            check=True
        )

    subprocess.run(
        [
            deno_path,
            "install",
            "--allow-scripts=npm:canvas",
            "--frozen"
        ],
        cwd=server_folder,
        check=True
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
        "fragment_retries": 5,
        "extractor_args": {
            "youtube": {
                "player_client": ["mweb"]
            }
        }
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        return ydl.prepare_filename(info)
