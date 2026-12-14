"""Per-speaker dialogue mouth animation regression tests."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "render-runner"))

from services.dialogue_animation import apply_dialogue_speaker_mouth_tracks


class DialogueSpeakerAnimationTests(unittest.TestCase):
    def test_only_the_matching_character_gets_timed_mouth_states(self):
        project = {
            "characters": {
                "hero": {"rig": [{"id": "mouth", "states": {
                    "closed": "hero/mouth_closed.png",
                    "half": "hero/mouth_half.png",
                    "open": "hero/mouth_open.png",
                }}]},
                "friend": {"rig": [{"id": "mouth", "states": {
                    "closed": "friend/mouth_closed.png",
                    "half": "friend/mouth_half.png",
                    "open": "friend/mouth_open.png",
                }}]},
            },
            "scenes": [{
                "duration": 4.0,
                "sprites": [
                    {"character_id": "hero", "part_states": {}},
                    {"character_id": "friend", "part_states": {}},
                ],
            }],
        }
        applied = apply_dialogue_speaker_mouth_tracks(project, {
            "dialogue_timeline": [{
                "character_id": "friend", "start_seconds": 1.0, "end_seconds": 2.0,
            }],
        })
        sprites = {item["character_id"]: item for item in project["scenes"][0]["sprites"]}
        self.assertGreater(applied, 0)
        self.assertNotIn("mouth", sprites["hero"]["part_states"])
        events = sprites["friend"]["part_states"]["mouth"]
        self.assertEqual(events[0], {"time": 1.0, "state": "half"})
        self.assertEqual(events[-1], {"time": 2.0, "state": "closed"})

    def test_dialogue_timeline_is_split_across_scene_boundaries(self):
        project = {
            "characters": {"hero": {"rig": [{"id": "mouth", "states": {
                "closed": "closed.png", "open": "open.png",
            }}]}},
            "scenes": [
                {"duration": 2.0, "sprites": [{"character_id": "hero", "part_states": {}}]},
                {"duration": 2.0, "sprites": [{"character_id": "hero", "part_states": {}}]},
            ],
        }
        _apply_dialogue_speaker_mouth_tracks(project, {"dialogue_timeline": [{
            "character_id": "hero", "start_seconds": 1.5, "end_seconds": 2.5,
        }]})
        first = project["scenes"][0]["sprites"][0]["part_states"]["mouth"]
        second = project["scenes"][1]["sprites"][0]["part_states"]["mouth"]
        self.assertEqual(first[0]["time"], 1.5)
        self.assertEqual(first[-1]["time"], 2.0)
        self.assertEqual(second[0]["time"], 0.0)
        self.assertEqual(second[-1]["time"], 0.5)


if __name__ == "__main__":
    unittest.main()
