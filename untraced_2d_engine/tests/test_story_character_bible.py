import json
import tempfile
import unittest
from pathlib import Path

from untraced_2d_engine.script_to_pipeline import build_universal_script_plan, parse_script
from untraced_2d_engine.story_character_bible import derive_story_character_bible


STORY = """Asha and Dev — The Missing Letter
Cast: Asha, Dev, Kaka

Scene 1: The Letter (0-5 sec)
Visual: Asha finds an old letter while Dev waits nearby.
Narrator: The evening changed everything.
Asha: Dev, he letter koni thevla?

Scene 2: The Visitor (5-11 sec)
Visual: Kaka arrives at the old house and speaks to Asha.
Dev: Kaka, tumhi ithe kase?
"""


class StoryCharacterBibleTests(unittest.TestCase):
    def test_cast_count_is_unique_and_excludes_narrator(self):
        scenes = parse_script(STORY)
        bible = derive_story_character_bible(STORY, scenes)
        self.assertEqual(bible["scene_count"], 2)
        self.assertEqual(bible["character_count"], 3)
        self.assertEqual(
            [item["display_name"] for item in bible["characters"]],
            ["Asha", "Dev", "Kaka"],
        )
        self.assertNotIn("Narrator", [item["display_name"] for item in bible["characters"]])

    def test_non_latin_character_names_receive_safe_ascii_asset_ids(self):
        story = "Cast: राधा, कृष्ण"
        bible = derive_story_character_bible(story, [{"scene_number": 1, "visual": "At the temple", "dialogues": []}])
        ids = [item["character_id"] for item in bible["characters"]]
        self.assertEqual(ids, ["character-001", "character-002"])
        self.assertTrue(all(identifier.isascii() for identifier in ids))

    def test_non_speaking_cast_member_is_included_and_scene_mapped(self):
        scenes = parse_script(STORY)
        bible = derive_story_character_bible(STORY, scenes)
        by_name = {item["display_name"]: item for item in bible["characters"]}
        self.assertEqual(by_name["Kaka"]["story_scene_numbers"], [2])
        self.assertEqual(by_name["Asha"]["story_scene_numbers"], [1, 2])

    def test_universal_plan_writes_dynamic_counts_and_character_bible(self):
        with tempfile.TemporaryDirectory() as temp:
            result = build_universal_script_plan(STORY, temp)
            plan = json.loads(Path(result["scene_plan"]).read_text(encoding="utf-8"))
            bible = json.loads(Path(plan["character_bible"]).read_text(encoding="utf-8"))
            self.assertEqual(plan["scene_count"], 2)
            self.assertEqual(plan["character_count"], 3)
            self.assertEqual(result["character_count"], "3")
            self.assertEqual(result["scene_count"], "2")
            self.assertEqual(len(plan["scenes"]), 2)
            self.assertEqual(bible["character_count"], 3)
            self.assertTrue(all("character_ids" in scene for scene in plan["scenes"]))
            self.assertIn("canonical generated reference", plan["scenes"][0]["visual_prompt"])
            self.assertFalse(bible["rules"]["fixed_scene_count"])
            self.assertFalse(bible["rules"]["fixed_character_count"])
            self.assertTrue(bible["rules"]["scene_cast_allowlist_required"])
            self.assertTrue(bible["rules"]["canonical_reference_is_visual_source_of_truth"])


if __name__ == "__main__":
    unittest.main()
