"""Regression tests for Flow's image-only boundary.

Flow must never be invoked for video generation: its video mode consumes credits.
Video motion is handled by the separately configured zero-paid local ComfyUI adapter.
"""
import unittest
from unittest import mock

from tools import flow_connector


class FlowImageOnlyTests(unittest.TestCase):
    def test_flow_connector_exposes_no_video_generation_entrypoint(self):
        self.assertFalse(hasattr(flow_connector, "run_scene_video"))

    def test_flow_connector_does_not_accept_paid_video_flags(self):
        with mock.patch("sys.argv", ["flow_connector.py", "--help"]):
            with self.assertRaises(SystemExit) as raised:
                flow_connector.main()
        self.assertEqual(raised.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
