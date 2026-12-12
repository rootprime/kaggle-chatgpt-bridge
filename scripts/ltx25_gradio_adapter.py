"""Authenticated LTX-2.5 Gradio adapter for authorized worker allocations.

The scheduler decides whether an allocation is eligible. This adapter only
uses the credential explicitly passed by that scheduler; it does not discover,
rotate, or manufacture identities or credentials.
"""
from __future__ import annotations

from typing import Any, Callable

from scripts.shot_scheduler import QuotaExhausted, TransientProviderError


_QUOTA_MARKERS = (
    "zerogpu", "runs limit", "quota", "rate limit", "too many requests", "http 429",
)
_TRANSIENT_MARKERS = (
    "timeout", "timed out", "connection", "temporarily unavailable",
    "gateway", "http 502", "http 503", "http 504",
)


class LTX25GradioAdapter:
    """One LTX-2.5 /run client per worker invocation."""

    def __init__(
        self,
        space: str = "Lightricks/LTX-2.5",
        timeout_seconds: int = 1200,
        height: int = 512,
        width: int = 768,
        duration_seconds: float = 4.0,
        seed_base: int = 20261211,
        quota_reader: Callable[..., Any] | None = None,
        client_factory: Callable[..., Any] | None = None,
        handle_file_fn: Callable[[str], Any] | None = None,
    ) -> None:
        if height % 64 or width % 64:
            raise ValueError("LTX-2.5 dimensions must be divisible by 64")
        if not 1.0 <= duration_seconds <= 5.0:
            raise ValueError("LTX-2.5 duration must be between 1 and 5 seconds")
        self.space = space
        self.timeout_seconds = timeout_seconds
        self.height = height
        self.width = width
        self.duration_seconds = duration_seconds
        self.seed_base = seed_base
        self._quota_reader = quota_reader
        self._client_factory = client_factory
        self._handle_file = handle_file_fn

    def _read_quota(self, token: str) -> Any:
        if self._quota_reader is None:
            from huggingface_hub import get_zero_gpu_quota
            reader = get_zero_gpu_quota
        else:
            reader = self._quota_reader
        return reader(token=token)

    def check_quota(self, credential: str) -> float:
        if not credential:
            raise ValueError("An allocation credential is required for quota preflight")
        quota = self._read_quota(credential)
        remaining = float(quota.remaining)
        if remaining <= 0:
            raise QuotaExhausted("Hugging Face ZeroGPU allocation quota is exhausted")
        return remaining

    def _client(self, credential: str) -> Any:
        if self._client_factory is None:
            from gradio_client import Client
            factory = Client
        else:
            factory = self._client_factory
        return factory(
            self.space,
            token=credential,
            httpx_kwargs={"timeout": self.timeout_seconds},
            verbose=False,
        )

    def _file_handle(self, path: str) -> Any:
        if self._handle_file is None:
            from gradio_client import handle_file
            handler = handle_file
        else:
            handler = self._handle_file
        return handler(path)

    @staticmethod
    def _video_path(result: Any) -> str:
        value = result[0] if isinstance(result, (tuple, list)) else result
        if isinstance(value, dict):
            value = value.get("path") or value.get("url")
        if not isinstance(value, str) or not value:
            raise RuntimeError(f"LTX-2.5 returned no video path: {result!r}")
        return value

    def generate(
        self,
        shot_number: int,
        prompt: str,
        continuity_frame: str,
        credential: str,
    ) -> dict[str, Any]:
        if shot_number < 1:
            raise ValueError("shot_number must be >= 1")
        if not prompt.strip():
            raise ValueError("prompt must not be blank")
        if not continuity_frame:
            raise ValueError("continuity_frame must identify the previous shot's final frame")
        try:
            client = self._client(credential)
            job = client.submit(
                prompt,
                self._file_handle(continuity_frame),
                self.height,
                self.width,
                self.duration_seconds,
                self.seed_base + shot_number,
                "conv",
                False,
                False,
                False,
                api_name="/run",
            )
            result = job.result()
            return {
                "video_path": self._video_path(result),
                "raw_result_type": type(result).__name__,
                "space": self.space,
                "model": "LTX-2.5",
                "seed": self.seed_base + shot_number,
                "height": self.height,
                "width": self.width,
                "duration_seconds": self.duration_seconds,
            }
        except (QuotaExhausted, TransientProviderError):
            raise
        except Exception as exc:
            message = str(exc)
            lowered = message.casefold()
            if any(marker in lowered for marker in _QUOTA_MARKERS):
                raise QuotaExhausted(message[:1000]) from exc
            if any(marker in lowered for marker in _TRANSIENT_MARKERS):
                raise TransientProviderError(message[:1000]) from exc
            raise
