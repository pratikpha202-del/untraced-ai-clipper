
import os
import time
import subprocess
import urllib.request
import yt_dlp

provider_process = None


def provider_is_running():
    try:
        with urllib.request.urlopen(
            "http://127.0.0.1:4416/ping",
            timeout=2
        ) as response:
            return response.status == 200
    except Exception:
        return False


def ensure_deno():
    global provider_process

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

    node_modules = os.path.join(server_folder, "node_modules")

    if not os.path.isdir(node_modules):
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

    if not provider_is_running():
        provider_process = subprocess.Popen(
            [
                deno_path,
                "run",
                "--no-prompt",
                "--allow-env",
                "--allow-net",
                "--allow-ffi=.",
                "--allow-read=.",
                "--allow-sys",
                "../src/main.ts",
                "--host",
                "127.0.0.1",
                "--port",
                "4416"
            ],
            cwd=node_modules,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
            env=os.environ.copy()
        )

    for _ in range(30):
        if provider_is_running():
            return

        if (
            provider_process is not None
            and provider_process.poll() is not None
        ):
            raise RuntimeError(
                "BGUTIL Provider server stopped during startup."
            )

        time.sleep(0.5)

    raise RuntimeError(
        "BGUTIL Provider server did not start on port 4416."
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
