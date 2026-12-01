import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.social_teasers import create_facebook_teasers


class FacebookTeaserTests(unittest.TestCase):
    def test_invalid_count_rejected_before_file_access(self):
        with self.assertRaises(ValueError):
            create_facebook_teasers("missing.mp4", "output", count=0)

    def test_invalid_duration_rejected_before_file_access(self):
        with self.assertRaises(ValueError):
            create_facebook_teasers("missing.mp4", "output", clip_seconds=10)

    def test_renders_distinct_named_teasers_with_youtube_cta_overlay(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "source.mp4"
            source.write_bytes(b"source")
            output = Path(temp) / "teasers"
            calls = []

            def fake_run(command, **kwargs):
                calls.append(command)
                Path(command[-1]).write_bytes(b"rendered")

            with patch("services.social_teasers._duration", return_value=180), \
                 patch("services.social_teasers.subprocess.run", side_effect=fake_run):
                result = create_facebook_teasers(
                    str(source), str(output), count=2, clip_seconds=25,
                    start_times=[10, 90],
                )

            self.assertEqual([Path(p).name for p in result],
                             ["facebook_teaser_01.mp4", "facebook_teaser_02.mp4"])
            self.assertTrue(all(Path(p).stat().st_size > 0 for p in result))
            self.assertEqual(len(calls), 2)
            self.assertTrue(all("WATCH THE FULL STORY" not in " ".join(c) for c in calls))
            self.assertTrue(all("overlay=0:0" in " ".join(c) for c in calls))
            self.assertTrue(all("between(t,21,25)" in " ".join(c) for c in calls))


if __name__ == "__main__":
    unittest.main()
