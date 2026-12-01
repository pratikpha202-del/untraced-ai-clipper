"""One-click, best-effort publishing of a long video and shared vertical clips."""
from __future__ import annotations

import uuid
from pathlib import Path

from services.facebook_reels import publish_page_reel
from services.instagram import publish_reel
from services.storage import create_presigned_download_url, delete_object, storage_configured, upload_file
from services.youtube_oauth import publish_video

def publish_all_platforms(long_video_path: str, short_paths: list[str], title: str, description: str,
                          privacy_status: str, session: dict, youtube_config: dict,
                          facebook_page: dict | None = None) -> list[dict]:
    """Publish the long video to YouTube and each short to YouTube, Instagram and Facebook.

    Each platform attempt is isolated: a failure on one platform does not prevent
    the remaining destinations from being attempted. No automatic retries are made.
    """
    results: list[dict] = []
    youtube_connected = bool(session.get("youtube_oauth_token"))
    instagram = session.get("instagram_oauth_token") or {}
    instagram_connected = bool(instagram.get("access_token") and instagram.get("user_id"))
    facebook_connected = bool(facebook_page and facebook_page.get("id") and facebook_page.get("access_token"))

    def attempt(platform: str, item: str, action):
        try:
            result = action()
            results.append({"platform": platform, "item": item, "status": "published", "result": result})
        except Exception as exc:
            results.append({"platform": platform, "item": item, "status": "failed", "message": f"{type(exc).__name__}: {exc}"})

    if youtube_connected:
        attempt("YouTube", "Long video", lambda: publish_video(
            long_video_path, title, description, privacy_status, session, youtube_config))
    else:
        results.append({"platform": "YouTube", "item": "Long video", "status": "skipped", "message": "YouTube is not connected."})

    for index, short_path in enumerate(short_paths, start=1):
        path = Path(short_path)
        label = f"Vertical clip {index}"
        if not path.is_file() or path.stat().st_size <= 0:
            results.append({"platform": "All", "item": label, "status": "failed", "message": "Clip file is missing or empty."})
            continue
        short_title = f"{title} | Short {index}"[:100]
        short_caption = (description.strip() + "\\n\\nFollow UNTRACED for more. #UNTRACED #Shorts #Reels").strip()[:2200]
        if youtube_connected:
            attempt("YouTube Shorts", label, lambda p=str(path), t=short_title: publish_video(
                p, t, short_caption, privacy_status, session, youtube_config))
        else:
            results.append({"platform": "YouTube Shorts", "item": label, "status": "skipped", "message": "YouTube is not connected."})

        if instagram_connected:
            if not storage_configured():
                results.append({"platform": "Instagram", "item": label, "status": "failed", "message": "Configure private R2 storage to create a temporary signed video URL for Meta."})
            else:
                object_key = f"publishing/tmp/{uuid.uuid4().hex}/{path.name}"
                try:
                    upload_file(str(path), object_key)
                    video_url = create_presigned_download_url(object_key, expires_in=3600)
                    result = publish_reel(video_url, short_caption, ig_user_id=instagram["user_id"],
                                          access_token=instagram["access_token"], share_to_feed=True)
                    results.append({"platform": "Instagram", "item": label, "status": "published", "result": result})
                except Exception as exc:
                    results.append({"platform": "Instagram", "item": label, "status": "failed", "message": f"{type(exc).__name__}: {exc}"})
                finally:
                    try:
                        delete_object(object_key)
                    except Exception:
                        pass
        else:
            results.append({"platform": "Instagram", "item": label, "status": "skipped", "message": "Instagram is not connected."})

        if facebook_connected:
            attempt("Facebook Reels", label, lambda p=str(path), t=short_title: publish_page_reel(
                p, t, short_caption, page_id=facebook_page["id"],
                page_access_token=facebook_page["access_token"]))
        else:
            results.append({"platform": "Facebook Reels", "item": label, "status": "skipped", "message": "Connect a Facebook Page with pages_manage_posts permission."})
    return results