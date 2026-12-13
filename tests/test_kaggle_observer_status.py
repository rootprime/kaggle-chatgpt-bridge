import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kaggle_observer_status import classify


class ObserverStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.receipt = self.root / "wan22_six_shot_receipt.json"
        self.video_dir = self.root
        self.ffprobe = patch("kaggle_observer_status.subprocess.run")
        self.mock_ffprobe = self.ffprobe.start()
        self.addCleanup(self.ffprobe.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def set_probe(self, width=480, height=832, codec="h264", fps="24/1", returncode=0):
        duration = 24.125
        payload = {
            "streams": [{
                "codec_type": "video", "codec_name": codec,
                "width": width, "height": height, "r_frame_rate": fps,
            }],
            "format": {"duration": str(duration), "size": "200000"},
        }
        self.mock_ffprobe.return_value = subprocess.CompletedProcess(
            args=["ffprobe"], returncode=returncode,
            stdout=json.dumps(payload), stderr="invalid data" if returncode else "",
        )

    def write_success(self):
        output = "wan22_six_shot_final.mp4"
        status = "WAN22_SIX_SHOT_SUCCESS"
        video = self.video_dir / output
        video.write_bytes(b"x" * 200_000)
        data = {
            "status": status,
            "shot_count": 6,
            "output": output,
            "output_bytes": video.stat().st_size,
            "shots": [{"shot": i, "status": "SUCCESS"} for i in range(1, 7)],
        }
        self.receipt.write_text(json.dumps(data))
        self.set_probe()

    def test_old_kernel_finish_time_is_flagged_stale(self):
        log = self.root / "kernel-log.txt"
        log.write_text('{"finished_utc": "2026-12-12T01:38:30.938685+00:00"}', encoding="utf-8")
        result = classify("TERMINAL", self.receipt, self.video_dir, log, "2026-12-12T17:54:39+00:00")
        self.assertTrue(result["stale_kernel_log"])
        self.assertGreater(result["kernel_log_age_seconds"], 900)

    def test_recent_kernel_finish_time_is_not_flagged_stale(self):
        log = self.root / "kernel-log.txt"
        log.write_text('{"finished_utc": "2026-12-12T17:53:00+00:00"}', encoding="utf-8")
        result = classify("TERMINAL", self.receipt, self.video_dir, log, "2026-12-12T17:54:39+00:00")
        self.assertFalse(result["stale_kernel_log"])
        self.assertLess(result["kernel_log_age_seconds"], 900)

    def test_terminal_gpu_unavailable_is_classified(self):
        log = self.root / "kernel-log.txt"
        log.write_text("RuntimeError: Kaggle GPU unavailable.", encoding="utf-8")
        result = classify("TERMINAL", self.receipt, self.video_dir, log)
        self.assertFalse(result["production_execution_verified"])
        self.assertEqual(result["kernel_failure"]["code"], "GPU_UNAVAILABLE")

    def test_terminal_missing_kaggle_credentials_is_classified(self):
        log = self.root / "kernel-log.txt"
        log.write_text("KAGGLE_USERNAME and KAGGLE_KEY must be configured", encoding="utf-8")
        result = classify("TERMINAL", self.receipt, self.video_dir, log)
        self.assertEqual(result["kernel_failure"]["code"], "CREDENTIALS_UNAVAILABLE")

    def test_terminal_unknown_failure_remains_explicit(self):
        log = self.root / "kernel-log.txt"
        log.write_text("Unrecognized worker crash", encoding="utf-8")
        result = classify("TERMINAL", self.receipt, self.video_dir, log)
        self.assertEqual(result["kernel_failure"]["code"], "KERNEL_TERMINAL_UNCLASSIFIED")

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

    def test_six_shot_receipt_and_ffprobe_valid_mp4_are_verified(self):
        self.write_success()
        result = classify("COMPLETE", self.receipt, self.video_dir)
        self.assertTrue(result["production_execution_verified"])
        self.assertEqual(result["successful_shots"], [1, 2, 3, 4, 5, 6])
        self.assertEqual(result["ffprobe"]["codec"], "h264")
        self.assertEqual(result["ffprobe"]["width"], 480)
        self.assertEqual(result["ffprobe"]["height"], 832)

    def test_missing_mp4_blocks_verification(self):
        self.write_success()
        (self.video_dir / "wan22_six_shot_final.mp4").unlink()
        result = classify("COMPLETE", self.receipt, self.video_dir)
        self.assertFalse(result["production_execution_verified"])

    def test_wrong_resolution_blocks_verification(self):
        self.write_success()
        self.set_probe(width=832, height=480)
        result = classify("COMPLETE", self.receipt, self.video_dir)
        self.assertFalse(result["production_execution_verified"])
        self.assertTrue(any("portrait_480x832" in reason for reason in result["reasons"]))

    def test_unreadable_mp4_blocks_verification(self):
        self.write_success()
        self.mock_ffprobe.side_effect = subprocess.CalledProcessError(1, ["ffprobe"], stderr="Invalid data")
        result = classify("COMPLETE", self.receipt, self.video_dir)
        self.assertFalse(result["production_execution_verified"])
        self.assertTrue(any("ffprobe could not validate MP4" in reason for reason in result["reasons"]))


if __name__ == "__main__":
    unittest.main()
