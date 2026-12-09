#!/usr/bin/env python3
"""Read-only audit of datasets owned by the authenticated Kaggle account."""
import csv
import io
import subprocess
import sys
from pathlib import Path

REPORT = Path("kaggle-dataset-audit.txt")
lines = [
    "UNTRACED Kaggle Dataset Audit",
    "Read-only: lists owned datasets and their file names; downloads nothing.",
    "",
]

def run(args):
    result = subprocess.run(
        ["kaggle", *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=180,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout or "No CLI error detail").strip()
        raise RuntimeError(f"kaggle {' '.join(args[:3])} failed (exit {result.returncode}): {detail[:1200]}")
    return result.stdout

def parse_csv(raw):
    raw = raw.lstrip("\ufeff").strip()
    if not raw:
        return []
    return list(csv.DictReader(io.StringIO(raw)))

def main():
    if not __import__("os").environ.get("KAGGLE_API_TOKEN"):
        raise RuntimeError("GitHub secret KAGGLE_API_TOKEN is missing.")
    datasets = []
    for page in range(1, 31):
        rows = parse_csv(run(["datasets", "list", "--mine", "--page", str(page), "--csv"]))
        if not rows:
            break
        datasets.extend(rows)
    if not datasets:
        lines.append("No owned datasets returned for this Kaggle account.")
    else:
        lines.append(f"Owned datasets found: {len(datasets)}")
        lines.append("")
    matches = []
    for item in datasets:
        ref = (item.get("ref") or item.get("Ref") or "").strip()
        title = (item.get("title") or item.get("Title") or "").strip()
        if not ref:
            continue
        lines.append(f"DATASET: {ref} | {title}")
        try:
            files = parse_csv(run(["datasets", "files", ref, "--page-size", "1000", "--csv"]))
        except Exception as exc:
            lines.append(f"  FILE LIST ERROR: {exc}")
            continue
        if not files:
            lines.append("  (No files listed)")
            continue
        for entry in files:
            name = (entry.get("name") or entry.get("Name") or entry.get("fileName") or "").strip()
            size = (entry.get("size") or entry.get("Size") or "").strip()
            lines.append(f"  FILE: {name}" + (f" | SIZE: {size}" if size else ""))
            low = name.lower()
            if "animagine" in low or low.endswith(".safetensors") or "comfyui" in low:
                matches.append((ref, title, name, size))
    lines.extend(["", "MODEL / COMFYUI CANDIDATE MATCHES"])
    if matches:
        for ref, title, name, size in matches:
            lines.append(f"MATCH: {ref} | {title} | {name}" + (f" | SIZE: {size}" if size else ""))
    else:
        lines.append("No filenames matching animagine, *.safetensors, or comfyui were found in owned datasets.")
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nReport written: {REPORT}")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"AUDIT FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
