import unittest
from pathlib import Path

from scripts.character_identity_qc import build_report, review_checklist


class CharacterIdentityQCTests(unittest.TestCase):
    def test_report_requires_human_review_and_never_claims_identity_verification(self):
        shots = [Path(f"shot_{index}.mp4") for index in range(1, 7)]
        samples = [
            {"shot": shot, "position": position, "timestamp_seconds": 1.0, "video": str(shots[shot-1])}
            for shot in range(1, 7)
            for position in ("25%", "50%", "75%")
        ]
        report = build_report(Path("founder.png"), shots, samples, Path("identity_review.jpg"))
        self.assertEqual(report["status"], "CHARACTER_IDENTITY_REVIEW_REQUIRED")
        self.assertFalse(report["automated_identity_verification"])
        self.assertFalse(report["publication_approval"])
        self.assertTrue(report["human_visual_review_required"])
        self.assertEqual(report["shot_count"], 6)
        self.assertEqual(len(report["samples"]), 18)
        self.assertTrue(any("light stubble" in item for item in report["review_checklist"]))

    def test_incomplete_evidence_is_explicitly_flagged(self):
        report = build_report(Path("founder.png"), [Path("shot_1.mp4")], [], Path("identity_review.jpg"))
        self.assertTrue(any("Expected six shots" in item for item in report["warnings"]))

    def test_checklist_covers_identity_anchors(self):
        text = " ".join(review_checklist()).lower()
        for anchor in ("hair", "facial hair", "face", "wardrobe", "character"):
            self.assertIn(anchor, text)


if __name__ == "__main__":
    unittest.main()
