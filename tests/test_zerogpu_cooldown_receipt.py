import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("GITHUB_REPOSITORY", "rootprime/kaggle-chatgpt-bridge")
os.environ.setdefault("GH_TOKEN", "unit-test-token")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from zerogpu_anonymous_resume import mark_waiting_for_cooldown


class CooldownReceiptTests(unittest.TestCase):
    def test_cooldown_state_is_explicit_and_preserves_checkpoint(self):
        now = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
        report = {
            "shots_generated": 5,
            "last_successful_shot": 5,
            "last_attempt_at_utc": "2026-12-10T07:55:00Z",
        }
        result = mark_waiting_for_cooldown(report, 6, now)
        self.assertEqual(result["status"], "WAITING_FOR_COOLDOWN")
        self.assertEqual(result["blocked_at_shot"], 6)
        self.assertEqual(result["shots_generated"], 5)
        self.assertEqual(result["last_successful_shot"], 5)
        self.assertEqual(result["retry_after_utc"], "2026-12-11T07:55:00Z")

    def test_stale_or_invalid_retry_timestamp_is_advanced(self):
        now = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
        for value in ("2026-12-01T11:49:21.477831+00:00", "not-a-date", None):
            with self.subTest(value=value):
                result = mark_waiting_for_cooldown({"last_attempt_at_utc": value}, 6, now)
                self.assertEqual(result["retry_after_utc"], "2026-12-11T08:00:00Z")


if __name__ == "__main__":
    unittest.main()
