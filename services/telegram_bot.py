"""Telegram remote-control bot for UNTRACED AI Studio.

Run as a separate, persistent worker with TELEGRAM_BOT_TOKEN,
TELEGRAM_ALLOWED_USER_IDS and GOOGLE_API_KEY in its environment.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any

from services.gemini_script import generate_video_script
from services.studio_project import create_project
from services.india_trends import fetch_india_top_trends

LOGGER = logging.getLogger("untraced.telegram")
API_ROOT = "https://api.telegram.org"
MAX_MESSAGE_LENGTH = 3500
POLL_TIMEOUT = 25


def _allowed_user_ids() -> set[int]:
    raw = os.getenv("TELEGRAM_ALLOWED_USER_IDS", "")
    result: set[int] = set()
    for item in raw.split(","):
        item = item.strip()
        if item.isdigit():
            result.add(int(item))
    return result


def parse_story_request(text: str) -> tuple[str, str, int]:
    """Parse '/story topic | Marathi | 10' or plain natural-language topic."""
    value = re.sub(r"^/(?:story|script)(?:@\w+)?\s*", "", text.strip(), flags=re.I)
    parts = [part.strip() for part in value.split("|")]
    topic = parts[0] if parts else ""
    language = parts[1].title() if len(parts) > 1 and parts[1] else "English"
    if language.lower() not in {"english", "hindi", "marathi"}:
        language = "English"
    try:
        minutes = int(parts[2]) if len(parts) > 2 and parts[2] else 8
    except ValueError:
        minutes = 8
    minutes = min(10, max(7, minutes))
    if not topic:
        raise ValueError("Topic missing. Example: /story The haunted room | English | 8")
    return topic, language, minutes


class TelegramStudioBot:
    def __init__(self, token: str, allowed_user_ids: set[int]):
        if not token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured.")
        if not allowed_user_ids:
            raise RuntimeError("Set TELEGRAM_ALLOWED_USER_IDS to your numeric Telegram user ID.")
        self.token = token
        self.allowed_user_ids = allowed_user_ids
        self.base_url = f"{API_ROOT}/bot{token}"
        self.offset = 0
        self.last_daily_trends_date: str | None = None
        self.last_trend_scan_attempt_at = 0.0
        self.last_project_by_user: dict[int, str] = {}
        self.project_refs_path = Path("projects") / ".telegram_refs.json"
        self.project_refs_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.project_refs = json.loads(self.project_refs_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.project_refs = {}
        import requests
        self.http = requests.Session()

    def _api(self, method: str, payload: dict[str, Any] | None = None,
             timeout: int = 40) -> Any:
        response = self.http.post(
            f"{self.base_url}/{method}", json=payload or {}, timeout=timeout
        )
        response.raise_for_status()
        body = response.json()
        if not body.get("ok"):
            raise RuntimeError(body.get("description", "Telegram API request failed"))
        return body.get("result")

    def send_text(self, chat_id: int, text: str, reply_markup: dict | None = None) -> None:
        chunks = [text[i:i + MAX_MESSAGE_LENGTH] for i in range(0, len(text), MAX_MESSAGE_LENGTH)]
        if not chunks:
            chunks = [" "]
        for index, chunk in enumerate(chunks):
            payload: dict[str, Any] = {"chat_id": chat_id, "text": chunk}
            if reply_markup and index == len(chunks) - 1:
                payload["reply_markup"] = reply_markup
            self._api("sendMessage", payload)

    def _register_project_ref(self, project_id: str) -> str:
        short_ref = hashlib.sha256(project_id.encode("utf-8")).hexdigest()[:16]
        self.project_refs[short_ref] = project_id
        self.project_refs_path.write_text(
            json.dumps(self.project_refs, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return short_ref

    def _keyboard(self, project_id: str) -> dict:
        short_ref = self._register_project_ref(project_id)
        return {"inline_keyboard": [[
            {"text": "Approve script", "callback_data": f"approve:{short_ref}"},
            {"text": "Regenerate", "callback_data": f"regen:{short_ref}"},
            {"text": "Reject", "callback_data": f"reject:{short_ref}"},
        ]]}

    @staticmethod
    def _manifest_path(project_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9-]{1,120}", project_id):
            raise ValueError("Invalid project reference.")
        return Path("projects") / project_id / "project.json"

    def _save_script(self, project: dict, script: str, language: str,
                     minutes: int, status: str = "awaiting_approval") -> None:
        folder = Path(project["folder"])
        scripts_dir = folder / "scripts"
        scripts_dir.mkdir(parents=True, exist_ok=True)
        (scripts_dir / "narration.txt").write_text(script, encoding="utf-8")
        manifest_path = folder / "project.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["script"] = {
            "file": "scripts/narration.txt",
            "language": language,
            "target_minutes": minutes,
            "word_count": len(script.split()),
            "status": status,
        }
        manifest["status"] = "script_" + status
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _generate(self, chat_id: int, user_id: int, request_text: str,
                  project_id: str | None = None) -> None:
        topic, language, minutes = parse_story_request(request_text)
        self.send_text(chat_id, f"UNTRACED is writing your {minutes}-minute {language} script about:\n{topic}\n\nThis may take a little time.")
        if project_id:
            manifest_path = self._manifest_path(project_id)
            if not manifest_path.is_file():
                raise FileNotFoundError("The previous project could not be found on this worker.")
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            project = {"project_id": project_id, "folder": str(manifest_path.parent), **manifest}
        else:
            project = create_project(topic)
            project_id = project["project_id"]
        script = generate_video_script(
            topic, language=language, target_minutes=minutes
        )
        self._save_script(project, script, language, minutes)
        self.last_project_by_user[user_id] = project_id
        word_count = len(script.split())
        self.send_text(
            chat_id,
            f"UNTRACED SCRIPT READY\n"
            f"Topic: {topic}\nLanguage: {language}\n"
            f"Target: {minutes} minutes\nWords: {word_count}\n"
            f"Project: {project_id}\n\n{script}",
            self._keyboard(project_id),
        )

    def _run_india_trends(self, chat_id: int, language: str = "Hindi") -> None:
        """Create up to five sourced India trend scripts and request explicit approval."""
        trends = fetch_india_top_trends(limit=5)
        if not trends:
            self.send_text(chat_id, "India Trend Radar could not verify any current topics from the free Google Trends feed. No scripts were invented.")
            return
        self.send_text(
            chat_id,
            f"UNTRACED INDIA TREND RADAR\n"
            f"Observed: {trends[0]['observed_at']}\n"
            f"Source coverage: Google Trends Trending Now (India) — one free public source\n"
            f"Evidence-backed topics found: {len(trends)}\n"
            f"Preparing up to {len(trends)} {language} script drafts. Each needs your approval."
        )
        completed = 0
        for item in trends:
            topic = item["topic"]
            evidence_lines = [
                f"Trend: {topic}",
                f"Source: {item['source']} ({item['source_url']})",
                f"Observed at: {item['observed_at']}",
                f"Google displayed traffic label: {item.get('traffic_label') or 'not supplied'}",
                "Note: this is a single-source trend signal, not proof of national audience size.",
            ]
            for news in item.get("news_evidence", []):
                evidence_lines.append(
                    f"Related coverage: {news.get('title') or 'Untitled'} | "
                    f"{news.get('source') or 'Unknown publisher'} | {news['url']}"
                )
            try:
                script = generate_video_script(
                topic,
                language=language,
                target_minutes=8,
                style="evidence-led India trend explainer",
                    research_context="\n".join(evidence_lines),
                )
                project = create_project(topic)
                self._save_script(project, script, language, 8, status="awaiting_approval")
            except Exception as error:
                LOGGER.exception("Could not prepare script for India trend: %s", topic)
                self.send_text(chat_id, f"Could not prepare a script for trend: {topic}\nReason: {error}")
                continue
            manifest_path = Path(project["folder"]) / "project.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["trend_radar"] = {
                **item,
                "editorial_status": "awaiting_script_approval",
                "script_language": language,
                "script_status": "awaiting_approval",
                "production_queued": False,
            }
            manifest_path.write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            self.send_text(
                chat_id,
                f"INDIA TREND #{item['rank']} — SCRIPT READY FOR APPROVAL\n"
                f"Topic: {topic}\n"
                f"Trend evidence: {item.get('traffic_label') or 'not supplied'}\n"
                f"Source: {item['source_url']}\n"
                f"Project: {project['project_id']}\n\n{script}",
                self._keyboard(project["project_id"]),
            )
            completed += 1
        self.send_text(
            chat_id,
            f"Trend scan complete: {completed}/{len(trends)} script drafts generated. "
            "Nothing has entered production; approve only the topics you want."
        )

    def _maybe_run_daily_trends(self) -> None:
        """Run once daily after 06:00 India time while the bot worker is alive."""
        now = datetime.now(ZoneInfo("Asia/Kolkata"))
        day_key = now.date().isoformat()
        if now.hour < 6 or self.last_daily_trends_date == day_key:
            return
        if time.time() - self.last_trend_scan_attempt_at < 1800:
            return
        self.last_trend_scan_attempt_at = time.time()
        chat_id = next(iter(self.allowed_user_ids))
        try:
            self._run_india_trends(chat_id, language="Hindi")
            self.last_daily_trends_date = day_key
        except Exception:
            LOGGER.exception("Scheduled India trend scan failed; it will retry on the next poll")
            try:
                self.send_text(chat_id, "Daily India trend scan failed. No topics were approved or queued; the worker will retry.")
            except Exception:
                LOGGER.exception("Could not report daily trend scan failure")

    def _handle_callback(self, callback: dict) -> None:
        user = callback.get("from", {})
        user_id = int(user.get("id", 0))
        callback_id = callback.get("id")
        data = str(callback.get("data", ""))
        if user_id not in self.allowed_user_ids:
            self._api("answerCallbackQuery", {
                "callback_query_id": callback_id,
                "text": "You are not authorized to control this bot.",
                "show_alert": True,
            })
            return
        try:
            action, short_ref = data.split(":", 1)
            project_id = self.project_refs.get(short_ref)
            if not project_id:
                raise ValueError("This action reference is unknown. Generate the script again.")
            manifest_path = self._manifest_path(project_id)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if action in {"approve", "reject"}:
                status = "approved" if action == "approve" else "rejected"
                manifest.setdefault("script", {})["status"] = status
                manifest["status"] = "script_" + status
                if isinstance(manifest.get("trend_radar"), dict):
                    manifest["trend_radar"]["script_status"] = status
                    manifest["trend_radar"]["editorial_status"] = "approved" if status == "approved" else "rejected"
                manifest_path.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                answer = ("Script approved. It is ready for the next production stage."
                          if action == "approve" else
                          "Script rejected. Send /story with updated instructions for a new version.")
                self._api("answerCallbackQuery", {"callback_query_id": callback_id, "text": answer})
                chat_id = int(callback.get("message", {}).get("chat", {}).get("id", user_id))
                self.send_text(chat_id, f"{answer}\nProject: {project_id}")
            elif action == "regen":
                self._api("answerCallbackQuery", {"callback_query_id": callback_id, "text": "Regenerating script..."})
                chat_id = int(callback.get("message", {}).get("chat", {}).get("id", user_id))
                topic = manifest.get("topic", "")
                language = manifest.get("script", {}).get("language", "English")
                minutes = manifest.get("script", {}).get("target_minutes", 8)
                self._generate(chat_id, user_id, f"/story {topic} | {language} | {minutes}", project_id)
            else:
                self._api("answerCallbackQuery", {"callback_query_id": callback_id, "text": "Unknown action."})
        except Exception:
            LOGGER.exception("Telegram callback failed")
            self._api("answerCallbackQuery", {
                "callback_query_id": callback_id, "text": "Action failed. Check worker logs.", "show_alert": True
            })

    def _handle_message(self, message: dict) -> None:
        chat = message.get("chat", {})
        sender = message.get("from", {})
        chat_id = int(chat.get("id", 0))
        user_id = int(sender.get("id", 0))
        if user_id not in self.allowed_user_ids or chat.get("type") != "private":
            self.send_text(chat_id, "This UNTRACED bot is private. Use the bot in a private chat from an authorized Telegram account.")
            return
        text = str(message.get("text", "")).strip()
        if not text:
            return
        command = text.split(maxsplit=1)[0].split("@", 1)[0].lower()
        if command in {"/start", "/help"}:
            self.send_text(chat_id,
                "UNTRACED AI STUDIO - TELEGRAM CONTROL\n\n"
                "Send a story/topic in normal language, or use:\n"
                "/story topic | English | 8\n"
                "/script topic | Marathi | 10\n"
                "/status - latest project status\n"
                "/trends [Hindi|Marathi|English] - India Top 5 + script drafts\n"
                "/help - commands\n\n"
                "The bot writes a full script and sends it here with Approve, Regenerate and Reject buttons. "
                "Default is English, 8 minutes. Supported languages: English, Hindi, Marathi."
            )
        elif command == "/trends":
            language = text.split(maxsplit=1)[1].strip().title() if len(text.split(maxsplit=1)) > 1 else "Hindi"
            if language.lower() not in {"hindi", "marathi", "english"}:
                self.send_text(chat_id, "Choose Hindi, Marathi or English: /trends Marathi")
            else:
                self._run_india_trends(chat_id, language=language)
        elif command == "/status":
            project_id = self.last_project_by_user.get(user_id)
            if not project_id:
                self.send_text(chat_id, "No project created in this bot session yet. Send a topic to begin.")
            else:
                path = self._manifest_path(project_id)
                if path.is_file():
                    data = json.loads(path.read_text(encoding="utf-8"))
                    self.send_text(chat_id, f"Project: {project_id}\nTopic: {data.get('topic', '')}\nStatus: {data.get('status', 'unknown')}")
                else:
                    self.send_text(chat_id, "Project files are not available on this worker.")
        elif command in {"/story", "/script"}:
            self._generate(chat_id, user_id, text)
        elif text.startswith("/"):
            self.send_text(chat_id, "Unknown command. Send /help to see commands.")
        else:
            self._generate(chat_id, user_id, f"/story {text}")

    def run_forever(self) -> None:
        LOGGER.info("UNTRACED Telegram bot polling started; allowed users=%s", len(self.allowed_user_ids))
        while True:
            try:
                updates = self._api("getUpdates", {
                    "offset": self.offset,
                    "timeout": POLL_TIMEOUT,
                    "allowed_updates": ["message", "callback_query"],
                }, timeout=POLL_TIMEOUT + 10)
                self._maybe_run_daily_trends()
                for update in updates or []:
                    self.offset = max(self.offset, int(update["update_id"]) + 1)
                    try:
                        if "callback_query" in update:
                            self._handle_callback(update["callback_query"])
                        elif "message" in update:
                            self._handle_message(update["message"])
                    except Exception as error:
                        LOGGER.exception("Telegram update failed")
                        message = update.get("message", {})
                        chat_id = message.get("chat", {}).get("id")
                        if chat_id:
                            try:
                                self.send_text(int(chat_id), f"Could not complete that request: {error}")
                            except Exception:
                                LOGGER.exception("Could not send Telegram error reply")
            except KeyboardInterrupt:
                LOGGER.info("Telegram bot stopping")
                raise
            except Exception:
                LOGGER.exception("Telegram polling error; retrying in 5 seconds")
                time.sleep(5)


def run_from_environment() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    allowed = _allowed_user_ids()
    bot = TelegramStudioBot(token, allowed)
    bot.run_forever()


if __name__ == "__main__":
    run_from_environment()
