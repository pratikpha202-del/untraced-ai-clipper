"""Tests for the cloud CPU dialogue renderer and Mithi voice mapping."""
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from dialogue_tts import build_dialogue_plan, mix_narration_and_dialogue
from services.mithi_edge_tts import MithiEdgeSessionSynthesizer


def write_wav(path: Path, seconds: float = 0.1) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(24000)
        audio.writeframes(b"\x00\x00" * int(24000 * seconds))


def sample_project():
    return {
        "script": {"language": "Marathi"},
        "voice": {"duration_seconds": 10.0},
        "flow": {"animatic": {"runtime_seconds": 10.0, "tracks": {"visual": [
            {"scene": 1, "start_seconds": 0.0, "end_seconds": 5.0},
            {"scene": 2, "start_seconds": 5.0, "end_seconds": 10.0},
        ]}}},
        "production": {
            "character_bible": {"characters": [
                {"id": "CHAR_01", "voice_profile": {"perceived_gender": "masculine"}},
                {"id": "CHAR_02", "voice_profile": {"perceived_gender": "feminine"}},
            ]},
            "scenes": [
                {"scene": 1, "dialogues": [
                    {"speaker_id": "CHAR_01", "text": "तू इथे काय करतोयस?"},
                    {"speaker_id": "CHAR_02", "text": "मी तुझी वाट पाहत होते."},
                ]},
                {"scene": 2, "dialogues": [
                    {"speaker_id": "CHAR_01", "text": "आता सगळं बदलणार आहे."},
                ]},
            ],
        },
    }


class FakeMithiModel:
    def __init__(self, device="cpu"):
        self.device = device
        self.calls = []

    def synthesize(self, text, *, lang, voice):
        self.calls.append((text, lang, voice))
        return b"audio"

    def save(self, audio, path):
        write_wav(Path(path))


class DialogueTtsTests(unittest.TestCase):
    def test_builds_scene_timed_marathi_dialogue_with_stable_gendered_voices(self):
        plan = build_dialogue_plan(sample_project())
        self.assertEqual(plan["language"], "mr")
        self.assertEqual(plan["duration_seconds"], 10.0)
        self.assertEqual(len(plan["dialogue"]), 3)
        self.assertEqual(plan["voice_profiles"], {"CHAR_01": "satvik", "CHAR_02": "charvi"})
        self.assertEqual(plan["dialogue"][0]["start_seconds"], 0.25)
        self.assertGreater(plan["dialogue"][2]["start_seconds"], 5.0)
        self.assertTrue(all(line["language"] == "mr" for line in plan["dialogue"]))

    def test_uses_actual_narration_duration_when_project_metadata_omits_it(self):
        project = sample_project()
        project["voice"] = {"file_id": "telegram-audio-id"}
        project["flow"] = {}
        plan = build_dialogue_plan(project, narration_duration_seconds=12.5)
        self.assertEqual(plan["duration_seconds"], 12.5)
        self.assertGreater(plan["dialogue"][-1]["start_seconds"], 0)

    def test_androgynous_and_gendered_characters_do_not_get_duplicate_voices(self):
        project = sample_project()
        project["production"]["character_bible"]["characters"].insert(
            0, {"id": "CHAR_00", "voice_profile": {"perceived_gender": "androgynous"}}
        )
        project["production"]["scenes"][0]["dialogues"].append(
            {"speaker_id": "CHAR_00", "text": "मीसुद्धा इथे आहे."}
        )
        plan = build_dialogue_plan(project)
        self.assertEqual(len(set(plan["voice_profiles"].values())), 3)

    def test_rejects_unknown_speaker_instead_of_inventing_voice(self):
        project = sample_project()
        project["production"]["scenes"][0]["dialogues"][0]["speaker_id"] = "UNKNOWN"
        with self.assertRaisesRegex(ValueError, "missing from the locked Character Bible"):
            build_dialogue_plan(project)

    def test_rejects_unsupported_script_language(self):
        project = sample_project()
        project["script"]["language"] = "Klingon"
        with self.assertRaisesRegex(ValueError, "does not support"):
            build_dialogue_plan(project)

    def test_mithi_session_loads_once_and_writes_valid_wav(self):
        with tempfile.TemporaryDirectory() as temp:
            model_dir = Path(temp) / "model"
            model_dir.mkdir()
            (model_dir / "run.py").write_text("# fake model entry", encoding="utf-8")
            instances = []

            def factory(device="cpu"):
                model = FakeMithiModel(device=device)
                instances.append(model)
                return model

            backend = MithiEdgeSessionSynthesizer(
                model_dir, device="cpu", threads=2, model_factory=factory
            )
            first = Path(temp) / "first.wav"
            second = Path(temp) / "second.wav"
            backend("नमस्कार", "mr", "satvik", first)
            backend("Hello", "en", "charvi", second)
            self.assertEqual(len(instances), 1)
            self.assertEqual(instances[0].calls, [
                ("नमस्कार", "mr", "satvik"), ("Hello", "en", "charvi")
            ])
            self.assertTrue(first.is_file())
            self.assertTrue(second.is_file())

    def test_mix_without_dialogue_windows_keeps_narration_audible(self):
        with tempfile.TemporaryDirectory() as temp:
            narration = Path(temp) / "narration.wav"
            dialogue = Path(temp) / "dialogue.wav"
            output = Path(temp) / "mixed.wav"
            write_wav(narration, 1)
            write_wav(dialogue, 1)
            def fake_ffmpeg(command, **kwargs):
                write_wav(output, 1)
            with patch("dialogue_tts._probe_audio_duration_seconds", side_effect=[1.0, 1.0]):
                with patch("dialogue_tts.subprocess.run", side_effect=fake_ffmpeg) as run:
                    mix_narration_and_dialogue(narration, dialogue, output)
            filters = run.call_args.args[0][run.call_args.args[0].index("-filter_complex") + 1]
            self.assertIn("volume='0.82'", filters)
            self.assertNotIn("between(t", filters)

    def test_mix_uses_narration_runtime_and_creates_output(self):
        with tempfile.TemporaryDirectory() as temp:
            narration = Path(temp) / "narration.wav"
            dialogue = Path(temp) / "dialogue.wav"
            output = Path(temp) / "mixed.wav"
            write_wav(narration, 2)
            write_wav(dialogue, 2)
            def fake_ffmpeg(command, **kwargs):
                write_wav(output, 3)
            with patch("dialogue_tts._probe_audio_duration_seconds", side_effect=[2.0, 3.0]):
                with patch("dialogue_tts.subprocess.run", side_effect=fake_ffmpeg) as run:
                    result = mix_narration_and_dialogue(
                        narration, dialogue, output,
                        dialogue_timeline=[
                            {"start_seconds": 0.25, "end_seconds": 1.5, "mute_end_seconds": 1.75},
                            {"start_seconds": 1.8, "end_seconds": 2.5},
                        ],
                    )
            self.assertEqual(result, output.resolve())
            filters = run.call_args.args[0][run.call_args.args[0].index("-filter_complex") + 1]
            self.assertIn("between(t", filters)
            self.assertIn("0.2500", filters)
            self.assertIn("1.7500", filters)
            self.assertIn("2.5000", filters)
            self.assertIn("volume=", filters)
            self.assertIn("duration=longest", filters)
            self.assertIn("-t", run.call_args.args[0])
            self.assertNotIn("sidechaincompress", filters)
            self.assertNotIn("duration=first", filters)

    def test_mix_uses_narration_runtime_and_creates_output(self):
        with tempfile.TemporaryDirectory() as temp:
            narration = Path(temp) / "narration.wav"
            dialogue = Path(temp) / "dialogue.wav"
            output = Path(temp) / "mixed.wav"
            write_wav(narration, 2)
            write_wav(dialogue, 2)
            def fake_ffmpeg(command, **kwargs):
                write_wav(output, 3)
            with patch("dialogue_tts._probe_audio_duration_seconds", side_effect=[2.0, 3.0]):
                with patch("dialogue_tts.subprocess.run", side_effect=fake_ffmpeg) as run:
                    result = mix_narration_and_dialogue(
                        narration, dialogue, output,
                        dialogue_timeline=[
                            {"start_seconds": 0.25, "end_seconds": 1.5, "mute_end_seconds": 1.75},
                            {"start_seconds": 1.8, "end_seconds": 2.5},
                        ],
                    )
            self.assertEqual(result, output.resolve())
            filters = run.call_args.args[0][run.call_args.args[0].index("-filter_complex") + 1]
            self.assertIn("between(t", filters)
            self.assertIn("0.2500", filters)
            self.assertIn("1.7500", filters)
            self.assertIn("2.5000", filters)
            self.assertIn("volume=", filters)
            self.assertIn("duration=longest", filters)
            self.assertIn("-t", run.call_args.args[0])
            self.assertNotIn("sidechaincompress", filters)
            self.assertNotIn("duration=first", filters)

    def test_cached_dialogue_plan_mutes_narrator_until_scene_end(self):
        plan = build_dialogue_plan(sample_project())
        first = plan["dialogue"][0]
        self.assertEqual(first["scene_end_seconds"], 5.0)
        with tempfile.TemporaryDirectory() as temp:
            narration = Path(temp) / "narration.wav"
            dialogue = Path(temp) / "dialogue.wav"
            output = Path(temp) / "mixed.wav"
            write_wav(narration, 10)
            write_wav(dialogue, 10)

            def fake_ffmpeg(command, **kwargs):
                write_wav(output, 10)

            with patch("dialogue_tts._probe_audio_duration_seconds", side_effect=[10.0, 10.0]):
                with patch("dialogue_tts.subprocess.run", side_effect=fake_ffmpeg) as run:
                    mix_narration_and_dialogue(
                        narration, dialogue, output,
                        dialogue_timeline=[{
                            **first,
                            "mute_end_seconds": first["scene_end_seconds"],
                        }],
                    )
            filters = run.call_args.args[0][run.call_args.args[0].index("-filter_complex") + 1]
            self.assertIn("between(t", filters)
            self.assertIn("0.2500", filters)
            self.assertIn("5.0000", filters)



if __name__ == "__main__":
    unittest.main()

    def test_cached_dialogue_plan_mutes_narrator_until_scene_end(self):
        plan = build_dialogue_plan(sample_project())
        first = plan["dialogue"][0]
        self.assertEqual(first["scene_end_seconds"], 5.0)
        with tempfile.TemporaryDirectory() as temp:
            narration = Path(temp) / "narration.wav"
            dialogue = Path(temp) / "dialogue.wav"
            output = Path(temp) / "mixed.wav"
            write_wav(narration, 10)
            write_wav(dialogue, 10)
            def fake_ffmpeg(command, **kwargs):
                write_wav(output, 10)
            with patch("dialogue_tts._probe_audio_duration_seconds", side_effect=[10.0, 10.0]):
                with patch("dialogue_tts.subprocess.run", side_effect=fake_ffmpeg) as run:
                    mix_narration_and_dialogue(
                        narration, dialogue, output,
                        dialogue_timeline=[{**first, "mute_end_seconds": first["scene_end_seconds"]}],
                    )
            filters = run.call_args.args[0][run.call_args.args[0].index("-filter_complex") + 1]
            self.assertIn("between(t", filters)
            self.assertIn("0.2500", filters)
            self.assertIn("5.0000", filters)


    unittest.main()

    def test_cached_dialogue_plan_mutes_narrator_until_scene_end(self):
        plan = build_dialogue_plan(sample_project())
        first = plan["dialogue"][0]
        self.assertEqual(first["scene_end_seconds"], 5.0)
        with tempfile.TemporaryDirectory() as temp:
            narration = Path(temp) / "narration.wav"
            dialogue = Path(temp) / "dialogue.wav"
            output = Path(temp) / "mixed.wav"
            write_wav(narration, 10)
            write_wav(dialogue, 10)
            def fake_ffmpeg(command, **kwargs):
                write_wav(output, 10)
            with patch("dialogue_tts._probe_audio_duration_seconds", side_effect=[10.0, 10.0]):
                with patch("dialogue_tts.subprocess.run", side_effect=fake_ffmpeg) as run:
                    mix_narration_and_dialogue(
                        narration, dialogue, output,
                        dialogue_timeline=[{**first, "mute_end_seconds": first["scene_end_seconds"]}],
                    )
            filters = run.call_args.args[0][run.call_args.args[0].index("-filter_complex") + 1]
            self.assertIn("between(t", filters)
            self.assertIn("0.2500", filters)
            self.assertIn("5.0000", filters)

