import tempfile
import unittest
from pathlib import Path

from services.gemini_visual_review import build_review_prompt


class GeminiVisualReviewTests(unittest.TestCase):
    def test_prompt_requires_strict_quality_review(self):
        prompt = build_review_prompt(12)
        self.assertIn("PASS or NEEDS WORK", prompt)
        self.assertIn("lip-sync/audio quality", prompt)
        self.assertIn("Top five concrete defects", prompt)
        self.assertIn("Do not invent motion", prompt)


if __name__ == "__main__":
    unittest.main()
