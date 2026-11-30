
import os
import yt_dlp


def get_video_info(url):
    options = {
        "quiet": True,
        "skip_download": True,
        "noplaylist": True
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)


def download_video(url, output_folder="downloads"):
    os.makedirs(output_folder, exist_ok=True)

    options = {
       "format": "best/bestvideo+bestaudio",
"extractor_args": {"youtube": {"player_client": ["android_vr"]}} ,
        "outtmpl": os.path.join(
            output_folder,
            "%(title).80s.%(ext)s"
        ),
        "quiet": True,
        "noplaylist": True
    }

    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        return ydl.prepare_filename(info)
