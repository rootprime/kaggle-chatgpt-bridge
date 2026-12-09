import json
import tempfile
import unittest
from pathlib import Path

from kaggle_observer_status import classify


class ObserverStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.receipt = self.root / "wan22_six_shot_receipt.json"
        self.video_dir = self.root

    def tearDown(self):
        self.tmp.cleanup()

    def write_success(self, shot_count=6):
        output = "wan22_six_shot_final.mp4" if shot_count == 6 else "wan22_2shot_continuity_test.mp4"
        status = "WAN22_SIX_SHOT_SUCCESS" if shot_count == 6 else "WAN22_TWO_SHOT_CONTINUITY_SUCCESS"
        data = {
            "status": status,
            "shot_count": shot_count,
            "output": output,
            "shots": [{"shot": i, "status": "SUCCESS"} for i in range(1, shot_count + 1)],
        }
        self.receipt.write_text(json.dumps(data))
        (self.video_dir / output).write_bytes(b"x" * 100_000)

    def test_complete_scheduler_state_without_receipt_is_not_verified(self):
        result = classify("COMPLETE", self.receipt, self.video_dir)
        self.assertFalse(result["production_execution_verified"])
        self.assertIn("pipeline receipt missing", result["reasons"])

    def test_stale_bootstrap_or_wrong_receipt_status_is_not_verified(self):
        self.write_success()
        data = json.loads(self.receipt.read_text())
        data["status"] = "BOOTSTRAP"
        self.receipt.write_text(json.dumps(data))
        result = classify("COMPLETE", self.receipt, self.video_dir)
        self.assertFalse(result["production_execution_verified"])

    def test_six_shot_receipt_and_real_mp4_are_verified(self):
        self.write_success(6)
        result = classify("COMPLETE", self.receipt, self.video_dir)
        self.assertTrue(result["production_execution_verified"])
        self.assertEqual(result["successful_shots"], [1, 2, 3, 4, 5, 6])

    def test_two_shot_diagnostic_receipt_is_verified_as_diagnostic(self):
        self.write_success(2)
        result = classify("COMPLETE", self.receipt, self.video_dir)
        self.assertTrue(result["execution_verified"])
        self.assertFalse(result["production_execution_verified"])
        self.assertEqual(result["shot_count"], 2)

    def test_missing_mp4_blocks_verification(self):
        self.write_success()
        (self.video_dir / "wan22_six_shot_final.mp4").unlink()
        result = classify("COMPLETE", self.receipt, self.video_dir)
        self.assertFalse(result["production_execution_verified"])


if __name__ == "__main__":
    unittest.main()
