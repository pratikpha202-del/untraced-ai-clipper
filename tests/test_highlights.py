import unittest

from services.highlights import _overlaps_excluded


class HighlightExclusionTests(unittest.TestCase):
    def test_detects_overlap_and_allows_disjoint_windows(self):
        excluded = [(20.0, 60.0), (100.0, 140.0)]
        self.assertTrue(_overlaps_excluded(50.0, 25, excluded))
        self.assertTrue(_overlaps_excluded(10.0, 20, excluded))
        self.assertFalse(_overlaps_excluded(60.0, 25, excluded))
        self.assertFalse(_overlaps_excluded(150.0, 25, excluded))

    def test_no_exclusions(self):
        self.assertFalse(_overlaps_excluded(0, 30, None))


if __name__ == "__main__":
    unittest.main()
