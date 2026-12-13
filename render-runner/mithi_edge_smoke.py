"""Real CPU smoke test for the pinned Mithi v1 Edge model."""
from __future__ import annotations

import tempfile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from services.mithi_edge_tts import MithiEdgeSessionSynthesizer


def main() -> None:
    model_dir = Path("models/mithi-v1-edge")
    backend = MithiEdgeSessionSynthesizer(model_dir, device="cpu", threads=2)
    samples = [
        ("नमस्कार, आज आपण एक छोटी गोष्ट ऐकणार आहोत.", "mr", "satvik"),
        ("नमस्ते, आज हम एक नई कहानी सुनेंगे।", "hi", "charvi"),
        ("Hello, this is a short CPU speech test.", "en", "anirban"),
    ]
    with tempfile.TemporaryDirectory(prefix="mithi-edge-smoke-") as directory:
        root = Path(directory)
        for index, (text, language, voice) in enumerate(samples, start=1):
            output = root / f"sample_{index}.wav"
            result = backend(text, language, voice, output)
            if result["sample_rate"] != 24000 or result["channels"] != 1 or result["duration_seconds"] <= 0:
                raise SystemExit("Mithi Edge smoke test produced invalid audio metadata.")
            print(
                f"PASS language={language} voice={voice} "
                f"duration={result['duration_seconds']:.2f}s bytes={output.stat().st_size}"
            )


if __name__ == "__main__":
    main()
