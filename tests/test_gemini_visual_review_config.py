"""Configuration regression tests for the Gemini visual reviewer."""
import importlib
import os
import unittest
from unittest.mock import patch

import services.gemini_visual_review as reviewer


class GeminiReviewModelConfigTests(unittest.TestCase):
    def test_empty_environment_uses_default_model(self):
        with patch.dict(os.environ, {"GEMINI_REVIEW_MODEL": ""}):
            importlib.reload(reviewer)
            self.assertEqual(reviewer.DEFAULT_MODEL, "gemini-3.5-flash-lite")

    def test_configured_model_is_preserved(self):
        with patch.dict(os.environ, {"GEMINI_REVIEW_MODEL": "custom-review-model"}):
            importlib.reload(reviewer)
            self.assertEqual(reviewer.DEFAULT_MODEL, "custom-review-model")


if __name__ == "__main__":
    unittest.main()
