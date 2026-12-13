"""Google Flow desktop bridge for reference-locked UNTRACED character rig parts.

This is an image-only local connector. It uses the user's signed-in Chrome/Flow
session, downloads the approved reference from private Drive through the Worker,
and checkpoints each transparent PNG back to the existing private Drive endpoint.
It never uses R2, video generation, paid API fallbacks, or Telegram image uploads.

Input JSON:
{
  "project_id": "the Telegram project id",
  "user_id": "numeric Telegram owner id",
  "characters": [{
    "id": "CHAR_01", "name": "Character name",
    "description": "...", "face": "...", "hair": "...",
    "skin_description": "...", "outfit": "...", "palette": "...",
    "identity_anchors": "...", "negative_constraints": "..."
  }]
}
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

import requests
from PIL import Image

PART_GUIDANCE = {
    "head": "full head silhouette including ears, hair and neck connection; keep face unobstructed",
    "torso": "torso and costume only, with shoulder and hip overlap margins for joints",
    "left_upper_arm": "left upper arm from shoulder to elbow, neutral anatomical pose, overlap padding at both joints",
    "left_lower_arm": "left forearm from elbow to wrist, overlap padding at both joints",
    "left_hand": "left hand with five anatomically plausible fingers, neutral relaxed pose",
    "right_upper_arm": "right upper arm from shoulder to elbow, neutral anatomical pose, overlap padding at both joints",
    "right_lower_arm": "right forearm from elbow to wrist, overlap padding at both joints",
    "right_hand": "right hand with five anatomically plausible fingers, neutral relaxed pose",
    "left_upper_leg": "left thigh from hip to knee, costume continuity and overlap padding at both joints",
    "left_lower_leg": "left lower leg from knee to ankle, costume continuity and overlap padding at both joints",
    "left_foot": "left foot and shoe, anatomically plausible neutral side-facing pose",
    "right_upper_leg": "right thigh from hip to knee, costume continuity and overlap padding at both joints",
    "right_lower_leg": "right lower leg from knee to ankle, costume continuity and overlap padding at both joints",
    "right_foot": "right foot and shoe, anatomically plausible neutral side-facing pose",
    "eyes": "eye layer only, aligned to the approved face reference; include open and closed expression states",
    "mouth": "isolated mouth sprite only, aligned to the approved face reference; include clearly separated neutral, open and closed mouth shapes; no surrounding face skin, chin, nose or other facial features",
}
PARTS = tuple(PART_GUIDANCE)


def _safe_token(value: str, label: str, pattern: str) -> str:
    value = str(value or "").strip()
    if not re.fullmatch(pattern, value):
        raise ValueError(f"Invalid {label}.")
    return value


def _identity_text(character: dict) -> str:
    fields = (
        ("Description", "description"), ("Face", "face"), ("Hair", "hair"),
        ("Skin", "skin_description"), ("Fixed outfit", "outfit"),
        ("Palette", "palette"), ("Identity anchors", "identity_anchors"),
    )
    values = []
    for label, key in fields:
        value = character.get(key)
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False, sort_keys=True)
        value = " ".join(str(value or "").split())
        if value:
            values.append(f"{label}: {value}")
    if not values:
        raise ValueError("Each character needs a visual identity description.")
    return " | ".join(values)


def build_part_prompt(character: dict, part_id: str) -> str:
    if part_id not in PART_GUIDANCE:
        raise ValueError("Unknown rig part.")
    character_id = str(character.get("id") or character.get("character_id") or "")
    identity = _identity_text(character)
    negatives = character.get("negative_constraints", "")
    if isinstance(negatives, (dict, list)):
        negatives = json.dumps(negatives, ensure_ascii=False, sort_keys=True)
    prompt = (
        "Create ONE isolated production-ready 2D anime character component on a "
        "perfectly flat, solid, uniform RGB(245,245,245) light-neutral background (#F5F5F5) "
        "with identical color in all four corners and across every pixel; absolutely no "
        "gradient, vignette, texture, shadow, glow, floor, border or background variation. "
        "Use the attached approved canonical character reference as the only visual "
        f"source of truth. Character ID: {character_id}. LOCKED IDENTITY: {identity}. "
        f"Draw ONLY this component: {part_id} — {PART_GUIDANCE[part_id]}. "
        "Match the reference exactly: same face, hair silhouette, skin tone, body "
        "proportions, costume, accessories, palette and line-art style. Keep the full "
        "component inside the canvas, centered and large, with clean edges. No other "
        "body parts, no labels, no text, no watermark, no cast shadow. Preserve extra "
        "overlap pixels at joints where applicable. Do not invent hidden anatomy."
    )
    if negatives:
        prompt += " Forbidden changes: " + " ".join(str(negatives).split()) + "."
    return prompt[:2048]


_U2NET_SESSION = None


def _remove_neutral_background(image: Image.Image) -> Image.Image:
    """Try exact neutral-color removal first, then Apache-2.0 U2-Net segmentation.

    The segmentation fallback is local CPU inference (no API, upload, or credits).
    It is only used when the strict edge-connected cutout rejects an uneven Flow
    background; it does not split a flattened character into hidden body parts.
    """
    from untraced_2d_engine.character_auto_generation import (
        _remove_edge_connected_neutral_background,
        CharacterAssetPipelineError,
    )
    rgba = image.convert("RGBA")
    try:
        return _remove_edge_connected_neutral_background(rgba)
    except CharacterAssetPipelineError as primary_error:
        try:
            from rembg import new_session, remove
            global _U2NET_SESSION
            if _U2NET_SESSION is None:
                _U2NET_SESSION = new_session("u2net")
            cutout = remove(rgba, session=_U2NET_SESSION).convert("RGBA")
            alpha_min, alpha_max = cutout.getchannel("A").getextrema()
            if alpha_min == 255 or alpha_max == 0 or cutout.getchannel("A").getbbox() is None:
                raise ValueError("U2-Net returned an empty or opaque cutout.")
            return cutout
        except ImportError:
            raise primary_error
        except Exception as fallback_error:
            raise ValueError(
                "Neutral background cutout and local U2-Net fallback both failed: "
                + str(fallback_error)[:300]
            ) from fallback_error


def prepare_transparent_png(source: Path, destination: Path) -> str:
    with Image.open(source) as opened:
        opened.load()
        if opened.format not in {"PNG", "JPEG", "WEBP"}:
            raise ValueError(f"Unsupported Flow image format: {opened.format}")
        image = opened.convert("RGBA")
        alpha_min, alpha_max = image.getchannel("A").getextrema()
        if alpha_min == 255:
            image = _remove_neutral_background(image)
            alpha_min, alpha_max = image.getchannel("A").getextrema()
        if alpha_min == 255 or alpha_max == 0 or image.getchannel("A").getbbox() is None:
            raise ValueError("Flow output did not produce a valid transparent foreground.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        image.save(destination, format="PNG", optimize=True)
    return hashlib.sha256(destination.read_bytes()).hexdigest()


class PrivateDriveRigBridge:
    def __init__(self, worker_url: str, token: str, project_id: str, user_id: str,
                 session: requests.Session | None = None):
        self.worker_url = worker_url.rstrip("/")
        self.token = token
        self.project_id = project_id
        self.user_id = user_id
        self.session = session or requests.Session()
        if not self.worker_url.startswith("https://") or not self.token:
            raise ValueError("HTTPS Worker URL and runner token are required.")

    def _url(self, path: str, params: dict) -> str:
        return self.worker_url + path + "?" + urlencode(params)

    def download_reference(self, character_id: str, destination: Path) -> Path:
        response = self.session.get(
            self._url("/render-character-asset", {
                "project_id": self.project_id, "user_id": self.user_id,
                "character_id": character_id, "asset_type": "reference",
            }),
            headers={"Authorization": "Bearer " + self.token}, timeout=120,
        )
        if response.status_code != 200:
            raise RuntimeError(f"Private Drive reference download failed ({response.status_code}): {response.text[:300]}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(response.content)
        with Image.open(destination) as image:
            image.verify()
        return destination

    def exists(self, character_id: str, part_id: str) -> bool:
        response = self.session.get(
            self._url("/render-character-asset", {
                "project_id": self.project_id, "user_id": self.user_id,
                "character_id": character_id, "asset_type": "rig_part", "asset_name": part_id,
            }),
            headers={"Authorization": "Bearer " + self.token}, timeout=90,
        )
        if response.status_code == 200:
            return True
        if response.status_code == 404:
            return False
        raise RuntimeError(f"Private Drive checkpoint lookup failed ({response.status_code}): {response.text[:300]}")

    def upload_part(self, character_id: str, part_id: str, path: Path, digest: str) -> dict:
        with path.open("rb") as stream:
            response = self.session.post(
                self.worker_url + "/internal/character-asset",
                headers={"Authorization": "Bearer " + self.token},
                data={
                    "project_id": self.project_id, "user_id": self.user_id,
                    "character_id": character_id, "asset_type": "rig_part",
                    "asset_name": part_id, "sha256": digest,
                },
                files={"file": (part_id + ".png", stream, "image/png")},
                timeout=180,
            )
        try:
            body = response.json()
        except ValueError:
            body = {"error": response.text[:300]}
        if response.status_code not in (200, 201) or not body.get("ok"):
            raise RuntimeError(f"Private Drive upload failed for {part_id} ({response.status_code}): {body}")
        return body


def _run_flow_character(character: dict, reference_path: Path, project_id: str, profile: str,
                        gflow_command: str, run: Callable) -> str:
    raw = str(character.get("id") or character.get("character_id") or "")
    flow_name = "ut_" + re.sub(r"[^A-Za-z0-9_-]+", "_", project_id)[-18:] + "_" + re.sub(r"[^A-Za-z0-9_-]+", "_", raw)[:24]
    description = _identity_text(character)
    command = [
        gflow_command, "character", "create", "--name", flow_name,
        "--prompt", description, "--image", str(reference_path),
        "--project", project_id, "--profile", profile, "--headed",
    ]
    result = run(command, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError("Flow character setup failed: " + (result.stderr or result.stdout or "")[-900:])
    return flow_name


def generate_part(character: dict, character_ref: Path, part_id: str, flow_character: str,
                  output_root: Path, profile: str, gflow_command: str,
                  project_id: str, run: Callable = subprocess.run) -> Path:
    with tempfile.TemporaryDirectory(prefix=f"rig_{part_id}_", dir=output_root) as temp:
        command = [
            gflow_command, "image", "--id", "rig-" + part_id,
            "--prompt", build_part_prompt(character, part_id),
            "--model", "Nano Banana 2", "--ratio", "1:1", "--outputs", "1",
            "--out", temp, "--profile", profile, "--timeout", "900", "--headed",
            "--project", project_id, "--character", flow_character,
        ]
        result = run(command, check=False, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"Flow generation failed for {part_id}: {(result.stderr or result.stdout or '')[-900:]}")
        outputs = sorted(
            path for path in Path(temp).iterdir()
            if path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
        )
        if len(outputs) != 1:
            raise RuntimeError(f"Flow returned {len(outputs)} images for {part_id}; expected exactly one.")
        destination = output_root / (part_id + ".png")
        # Reject a generated image if the local cutout cannot safely identify its background.
        with Image.open(outputs[0]) as image:
            image.load()
            rgba = image.convert("RGBA")
            if rgba.getchannel("A").getextrema()[0] == 255:
                rgba = _remove_neutral_background(rgba)
            rgba.save(destination, format="PNG", optimize=True)
        with Image.open(destination) as check:
            check.load()
            alpha_min, alpha_max = check.getchannel("A").getextrema()
            if alpha_min == 255 or alpha_max == 0 or check.getchannel("A").getbbox() is None:
                raise ValueError(f"{part_id} failed transparent PNG validation.")
        return destination


def process_manifest(manifest_path: Path, *, worker_url: str, token: str,
                     user_id_override: str = "", profile: str = "default", gflow_command: str = "gflow",
                     max_parts: int | None = None, run: Callable = subprocess.run) -> dict:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    project_id = _safe_token(data.get("project_id"), "project_id", r"[A-Za-z0-9_-]{16,100}")
    user_id = _safe_token(user_id_override or data.get("user_id"), "user_id", r"[1-9]\d{0,19}")
    character_bible = data.get("character_bible") or data.get("production", {}).get("character_bible") or {}
    characters = data.get("characters") or character_bible.get("characters")
    if not isinstance(characters, list) or not characters:
        raise ValueError("Input must contain a non-empty characters array.")
    if max_parts is not None and max_parts < 1:
        raise ValueError("--max-parts must be at least one.")
    bridge = PrivateDriveRigBridge(worker_url, token, project_id, user_id)
    output_root = manifest_path.parent / "flow_rig_parts"
    output_root.mkdir(parents=True, exist_ok=True)
    doctor = run([gflow_command, "doctor", "--profile", profile], check=False, capture_output=True, text=True)
    if doctor.returncode != 0:
        raise RuntimeError("Google Flow browser session is not ready. Sign in through Chrome and run gflow doctor.")

    uploaded, skipped, failures = [], [], []
    remaining = max_parts
    for character in characters:
        if not isinstance(character, dict):
            raise ValueError("Each character must be an object.")
        character_id = _safe_token(character.get("id") or character.get("character_id"),
                                   "character_id", r"[A-Za-z0-9_-]{1,64}")
        ref_path = bridge.download_reference(character_id, output_root / character_id / "canonical_reference.png")
        flow_character = _run_flow_character(character, ref_path, project_id, profile, gflow_command, run)
        for part_id in PARTS:
            if remaining is not None and remaining <= 0:
                break
            if bridge.exists(character_id, part_id):
                skipped.append(f"{character_id}/{part_id}")
                continue
            folder = output_root / character_id
            folder.mkdir(parents=True, exist_ok=True)
            try:
                image_path = generate_part(character, ref_path, part_id, flow_character,
                                            folder, profile, gflow_command, project_id, run)
                digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
                bridge.upload_part(character_id, part_id, image_path, digest)
                uploaded.append(f"{character_id}/{part_id}")
                if remaining is not None:
                    remaining -= 1
            except Exception as exc:
                failures.append({"character_id": character_id, "part": part_id,
                                 "error": f"{type(exc).__name__}: {exc}"})
                # Stop on the first error for this character; preserve all earlier checkpoints.
                break
        if remaining is not None and remaining <= 0:
            break
    return {"project_id": project_id, "uploaded": uploaded, "skipped_existing": skipped,
            "failures": failures, "note": "Parts are private-Drive checkpoints only; independent rig QC and manifest approval remain required."}


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate UNTRACED character rig PNGs with Google Flow (image-only).")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--profile", default="default")
    parser.add_argument("--gflow-command", default="gflow")
    parser.add_argument("--max-parts", type=int, help="Limit this run; use 1 for a safe connection test.")
    parser.add_argument("--worker-url", default=os.getenv("UNTRACED_WORKER_URL", ""))
    parser.add_argument("--token", default=os.getenv("RENDER_RUNNER_TOKEN", ""))
    parser.add_argument("--user-id", default=os.getenv("UNTRACED_USER_ID", ""), help="Telegram owner ID if it is not present in the exported project JSON.")
    args = parser.parse_args()
    try:
        result = process_manifest(args.manifest, worker_url=args.worker_url, token=args.token,
                                  user_id_override=args.user_id, profile=args.profile, gflow_command=args.gflow_command,
                                  max_parts=args.max_parts)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result["failures"] else 0
    except Exception as exc:
        print(f"Flow rig connector failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
