import importlib.util
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

# Keep these state-machine tests independent of CUDA and heavyweight packages.
requests_stub = types.ModuleType("requests")
class DummySession:
    def request(self, *args, **kwargs):
        raise AssertionError("network must not be used in unit tests")
requests_stub.Session = DummySession
torch_stub = types.ModuleType("torch")
sys.modules.setdefault("requests", requests_stub)
sys.modules.setdefault("torch", torch_stub)

spec = importlib.util.spec_from_file_location("colab_worker", "colab/colab_worker.py")
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)

class WorkerStateTests(unittest.TestCase):
    def state_for(self, comments):
        with patch.object(worker, "call", return_value=comments):
            return worker.state(42)

    def comment(self, author, marker, age_seconds=0):
        created = datetime.now(timezone.utc) - timedelta(seconds=age_seconds)
        return {
            "user": {"login": author},
            "body": marker,
            "created_at": created.isoformat().replace("+00:00", "Z"),
        }

    def test_foreign_done_marker_cannot_suppress_job(self):
        self.assertFalse(self.state_for([
            self.comment("untrusted-contributor", "<!-- COLAB_DONE -->")
        ]))

    def test_owner_done_marker_suppresses_completed_job(self):
        self.assertTrue(self.state_for([
            self.comment("rootprime", "<!-- COLAB_DONE -->")
        ]))

    def test_foreign_fresh_lease_is_ignored(self):
        self.assertFalse(self.state_for([
            self.comment("untrusted-contributor", "<!-- COLAB_LEASE -->")
        ]))

    def test_owner_fresh_lease_prevents_duplicate_claim(self):
        self.assertTrue(self.state_for([
            self.comment("rootprime", "<!-- COLAB_LEASE -->", age_seconds=60)
        ]))

    def test_owner_expired_lease_allows_recovery(self):
        self.assertFalse(self.state_for([
            self.comment("rootprime", "<!-- COLAB_LEASE -->", age_seconds=1300)
        ]))

if __name__ == "__main__":
    unittest.main()
