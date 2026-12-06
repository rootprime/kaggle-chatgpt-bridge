"""Runtime helpers for the Wan 2.2 Kaggle production pipeline.

This module never cancels or terminates a Kaggle process. Watchdog events are
notifications only. A push channel is active only when WATCHDOG_WEBHOOK_URL is
configured in Kaggle secrets.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.request
from pathlib import Path
from datetime import datetime, timezone

WEIGHT_FILES = {
    "wan2.2_ti2v_5B_fp16.safetensors": ("diffusion_models", "diffusion"),
    "wan2.2_vae.safetensors": ("vae", "vae"),
    "umt5_xxl_fp8_e4m3fn_scaled.safetensors": ("text_encoders", "text_encoder"),
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path: Path, chunk_size: int = 8 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _find_dataset_root() -> Path:
    input_root = Path("/kaggle/input")
    if not input_root.exists():
        raise RuntimeError("Kaggle Dataset input root /kaggle/input is missing.")
    matches = []
    for candidate in input_root.iterdir():
        if not candidate.is_dir():
            continue
        if all((candidate / rel).is_file() for rel in WEIGHT_FILES):
            matches.append(candidate)
    if len(matches) != 1:
        found = [str(p) for p in matches]
        raise RuntimeError(
            "Expected exactly one attached Wan model Dataset containing all three "
            f"required files; found {len(matches)} candidates: {found}. "
            "No network download was attempted."
        )
    return matches[0]


def mount_model_cache(model_base: Path) -> dict:
    """Symlink verified, read-only Dataset files into ComfyUI model folders."""
    dataset_root = _find_dataset_root()
    manifest_path = dataset_root / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError(f"Model Dataset manifest is missing: {manifest_path}")
    manifest = json.loads(manifest_path.read_text())
    expected = manifest.get("files", {})
    result = {}
    for filename, (folder, key) in WEIGHT_FILES.items():
        source = dataset_root / filename
        if not source.is_file() or source.stat().st_size < 1024 * 1024:
            raise RuntimeError(f"Cached model file is missing or too small: {source}")
        expected_sha = expected.get(filename, {}).get("sha256")
        if not expected_sha:
            raise RuntimeError(f"SHA-256 missing from Dataset manifest for {filename}")
        actual_sha = sha256_file(source)
        if actual_sha.lower() != str(expected_sha).lower():
            raise RuntimeError(f"SHA-256 mismatch for cached model file: {filename}")
        target = model_base / folder / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() or target.is_symlink():
            if target.is_symlink() and target.resolve() == source.resolve():
                pass
            else:
                raise RuntimeError(f"Refusing to overwrite existing model path: {target}")
        else:
            target.symlink_to(source)
        result[key] = {
            "path": str(source),
            "bytes": source.stat().st_size,
            "sha256": actual_sha,
            "cache_hit": True,
        }
    return {"dataset_root": str(dataset_root), "files": result}


def notify(event: str, details: dict) -> dict:
    """Emit a log marker and optionally POST to a configured webhook."""
    payload = {"event": event, "utc": utc_now(), **details}
    encoded = json.dumps(payload, ensure_ascii=False)
    print("WATCHDOG_NOTIFICATION=" + encoded, flush=True)
    webhook = os.environ.get("WATCHDOG_WEBHOOK_URL", "").strip()
    if not webhook:
        try:
            from kaggle_secrets import UserSecretsClient
            webhook = UserSecretsClient().get_secret("WATCHDOG_WEBHOOK_URL").strip()
        except Exception:
            webhook = ""
    if not webhook:
        print(
            "WATCHDOG_NOTIFICATION_CHANNEL_NOT_CONFIGURED="
            + json.dumps({"event": event, "required_secret": "WATCHDOG_WEBHOOK_URL"}),
            flush=True,
        )
        return {"delivered": False, "reason": "webhook_not_configured", "payload": payload}
    request = urllib.request.Request(
        webhook,
        data=encoded.encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return {"delivered": 200 <= response.status < 300, "http_status": response.status, "payload": payload}
    except Exception as exc:
        print("WATCHDOG_NOTIFICATION_DELIVERY_FAILED=" + repr(exc), flush=True)
        return {"delivered": False, "reason": repr(exc), "payload": payload}


class PhaseBudget:
    """Observes phase budgets and emits one alert; never interrupts the phase."""
    def __init__(self, name: str, budget_seconds: int, receipt: dict, save):
        self.name = name
        self.budget_seconds = int(budget_seconds)
        self.receipt = receipt
        self.save = save
        self.started = time.monotonic()
        self.alerted = False
        self.receipt.setdefault("phase_timings", {})[name] = {
            "started_utc": utc_now(),
            "budget_seconds": self.budget_seconds,
        }
        self.save()

    def checkpoint(self, progress: dict | None = None):
        elapsed = round(time.monotonic() - self.started, 1)
        entry = self.receipt.setdefault("phase_timings", {}).setdefault(self.name, {})
        entry.update({"elapsed_seconds": elapsed, "last_progress_utc": utc_now(), "last_progress": progress or {}})
        if elapsed >= self.budget_seconds and not self.alerted:
            self.alerted = True
            entry["budget_alerted_utc"] = utc_now()
            self.save()
            notify("PHASE_BUDGET_EXCEEDED", {
                "phase": self.name,
                "elapsed_seconds": elapsed,
                "budget_seconds": self.budget_seconds,
                "action": "notification_only; execution continues",
                "progress": progress or {},
            })
        self.save()

    def finish(self, status: str = "completed"):
        elapsed = round(time.monotonic() - self.started, 1)
        entry = self.receipt.setdefault("phase_timings", {}).setdefault(self.name, {})
        entry.update({"elapsed_seconds": elapsed, "finished_utc": utc_now(), "status": status})
        self.save()
