import unittest

from services.highlights import _overlaps_excluded, _fallback_starts


class HighlightExclusionTests(unittest.TestCase):
    def test_detects_overlap_and_allows_disjoint_windows(self):
        excluded = [(20.0, 60.0), (100.0, 140.0)]
        self.assertTrue(_overlaps_excluded(50.0, 25, excluded))
        self.assertTrue(_overlaps_excluded(10.0, 20, excluded))
        self.assertFalse(_overlaps_excluded(60.0, 25, excluded))
        self.assertFalse(_overlaps_excluded(150.0, 25, excluded))

    def test_no_exclusions(self):
        self.assertFalse(_overlaps_excluded(0, 30, None))

    def test_fallback_respects_excluded_ranges(self):
        starts = _fallback_starts(180, 3, 25, [(0, 50), (80, 110)])
        self.assertEqual(len(starts), 3)
        for start in starts:
            self.assertFalse(_overlaps_excluded(start, 25, [(0, 50), (80, 110)]))


if __name__ == "__main__":
    unittest.main()
