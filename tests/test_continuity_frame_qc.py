import unittest

from scripts.continuity_frame_qc import analyze


class ContinuityFrameQCTests(unittest.TestCase):
    def test_similar_first_frames_have_no_automatic_flag(self):
        report = analyze([
            {"shot": 1, "ssim_global_luminance": 0.91, "mean_absolute_error": 0.08},
            {"shot": 2, "ssim_global_luminance": 0.72, "mean_absolute_error": 0.17},
        ])
        self.assertEqual(report["status"], "CONTINUITY_SIMILARITY_SCREEN_NO_OBVIOUS_FLAGS")
        self.assertTrue(report["human_visual_review_required"])
        self.assertFalse(report["publication_approval"])

    def test_divergent_first_frame_is_flagged_for_review(self):
        report = analyze([
            {"shot": 3, "ssim_global_luminance": 0.12, "mean_absolute_error": 0.42},
        ])
        self.assertEqual(report["status"], "CONTINUITY_CHECK_FLAGGED")
        self.assertIn("Shot 3", report["warnings"][0])
        self.assertFalse(report["publication_approval"])

    def test_threshold_boundary_is_not_flagged(self):
        report = analyze([
            {"shot": 1, "ssim_global_luminance": 0.35, "mean_absolute_error": 0.28},
        ])
        self.assertEqual(report["status"], "CONTINUITY_SIMILARITY_SCREEN_NO_OBVIOUS_FLAGS")


if __name__ == "__main__":
    unittest.main()
