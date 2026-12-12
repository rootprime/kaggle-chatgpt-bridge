import unittest
from types import SimpleNamespace

from scripts.ltx25_gradio_adapter import LTX25GradioAdapter
from scripts.shot_scheduler import QuotaExhausted, TransientProviderError


class FakeJob:
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error

    def result(self):
        if self._error:
            raise self._error
        return self._result


class FakeClient:
    def __init__(self, result=None, error=None):
        self.result_value = result
        self.error = error
        self.calls = []

    def submit(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return FakeJob(self.result_value, self.error)


class LTXAdapterTests(unittest.TestCase):
    def test_quota_reader_uses_only_passed_allocation_token(self):
        seen = []
        adapter = LTX25GradioAdapter(
            quota_reader=lambda **kwargs: (seen.append(kwargs) or SimpleNamespace(remaining=123))
        )
        self.assertEqual(adapter.check_quota("allocation-secret"), 123)
        self.assertEqual(seen, [{"token": "allocation-secret"}])

    def test_zero_quota_raises_quota_exhausted(self):
        adapter = LTX25GradioAdapter(
            quota_reader=lambda **kwargs: SimpleNamespace(remaining=0)
        )
        with self.assertRaises(QuotaExhausted):
            adapter.check_quota("allocation-secret")

    def test_generate_uses_previous_frame_and_verified_run_schema(self):
        client = FakeClient(result=("/tmp/shot.mp4", None, 77, 97))
        captured = {}

        def factory(space, **kwargs):
            captured["client"] = (space, kwargs)
            return client

        adapter = LTX25GradioAdapter(
            space="approved-team/ltx-worker-two",
            client_factory=factory,
            handle_file_fn=lambda path: "FILE:" + path,
            height=768,
            width=512,
        )
        result = adapter.generate(3, "animate the founder", "/tmp/shot_2_last_frame.png", "token")
        self.assertEqual(result["video_path"], "/tmp/shot.mp4")
        self.assertEqual(result["seed"], 20261214)
        args, kwargs = client.calls[0]
        self.assertEqual(args[:5], (
            "animate the founder", "FILE:/tmp/shot_2_last_frame.png",
            768, 512, 4.0,
        ))
        self.assertEqual(kwargs, {"api_name": "/run"})
        self.assertEqual(captured["client"][0], "approved-team/ltx-worker-two")
        self.assertEqual(captured["client"][1]["token"], "token")

    def test_provider_quota_error_is_classified(self):
        client = FakeClient(error=RuntimeError("You have exceeded your ZeroGPU runs limit"))
        adapter = LTX25GradioAdapter(
            client_factory=lambda *args, **kwargs: client,
            handle_file_fn=lambda path: path,
        )
        with self.assertRaises(QuotaExhausted):
            adapter.generate(1, "prompt", "frame.png", "token")

    def test_network_timeout_is_classified_as_transient(self):
        client = FakeClient(error=TimeoutError("connection timed out"))
        adapter = LTX25GradioAdapter(
            client_factory=lambda *args, **kwargs: client,
            handle_file_fn=lambda path: path,
        )
        with self.assertRaises(TransientProviderError):
            adapter.generate(1, "prompt", "frame.png", "token")

    def test_vertical_production_dimensions_are_portrait(self):
        adapter = LTX25GradioAdapter(height=768, width=512)
        self.assertGreater(adapter.height, adapter.width)
        self.assertEqual((adapter.height, adapter.width), (768, 512))

    def test_invalid_dimensions_are_rejected(self):
        with self.assertRaises(ValueError):
            LTX25GradioAdapter(width=770)


if __name__ == "__main__":
    unittest.main()
