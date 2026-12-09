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
import shutil
import subprocess
import sys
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


def _root_has_weights(candidate: Path) -> bool:
    return candidate.is_dir() and all((candidate / name).is_file() for name in WEIGHT_FILES)


def _find_dataset_root() -> Path:
    """Find the cached weights on Kaggle, Colab/Drive, or via KaggleHub."""
    roots = []
    configured = os.environ.get("WAN22_MODEL_CACHE_DIR", "").strip()
    if configured:
        roots.append(Path(configured).expanduser())
    roots.extend([
        Path("/kaggle/input"),
        Path("/content/wan22-model-cache"),
        Path("/content/drive/MyDrive/wan22-model-cache"),
    ])
    matches = []
    for root in roots:
        if _root_has_weights(root):
            matches.append(root)
            continue
        if root.is_dir():
            # Kaggle mounts datasets one level below /kaggle/input; KaggleHub may
            # return a versioned cache path. Search only for the distinctive
            # diffusion checkpoint, then validate the complete three-file set.
            for marker in root.rglob("wan2.2_ti2v_5B_fp16.safetensors"):
                candidate = marker.parent
                if _root_has_weights(candidate):
                    matches.append(candidate)
    unique = list(dict.fromkeys(p.resolve() for p in matches))
    if len(unique) == 1:
        return unique[0]
    if len(unique) > 1:
        raise RuntimeError(f"Multiple Wan model caches found; set WAN22_MODEL_CACHE_DIR to one: {[str(p) for p in unique]}")

    try:
        import kagglehub
    except ImportError:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "kagglehub"],
            check=True, timeout=300,
        )
        import kagglehub
    # Configure a Kaggle API file when environment/Kaggle/Colab secrets exist.
    # Public datasets still work anonymously if no credentials are available.
    try:
        _configure_kaggle_cli()
    except Exception:
        pass
    try:
        downloaded = Path(kagglehub.dataset_download("hrootwe/wan22-model-cache"))
    except Exception as exc:
        raise RuntimeError(
            "Wan model cache was not found locally and KaggleHub could not download "
            "hrootwe/wan22-model-cache. On Colab, provide Kaggle credentials for a "
            "private Dataset or set WAN22_MODEL_CACHE_DIR to a folder containing all "
            "three model files. No alternate or unverified weights will be used."
        ) from exc
    if _root_has_weights(downloaded):
        return downloaded
    for marker in downloaded.rglob("wan2.2_ti2v_5B_fp16.safetensors"):
        candidate = marker.parent
        if _root_has_weights(candidate):
            return candidate
    raise RuntimeError(
        f"KaggleHub downloaded the Dataset but the three required model files were not found under {downloaded}."
    )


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


CHECKPOINT_DATASET_ID = "hrootwe/wan22-six-shot-checkpoints"


def _configure_kaggle_cli() -> None:
    """Configure Kaggle CLI from Kaggle Secrets; never print credentials."""
    username = os.environ.get("KAGGLE_USERNAME", "").strip()
    key = os.environ.get("KAGGLE_KEY", "").strip()
    if not username or not key:
        try:
            from kaggle_secrets import UserSecretsClient
            client = UserSecretsClient()
            username = client.get_secret("KAGGLE_USERNAME").strip()
            key = client.get_secret("KAGGLE_KEY").strip()
        except Exception:
            try:
                from google.colab import userdata
                username = str(userdata.get("KAGGLE_USERNAME") or "").strip()
                key = str(userdata.get("KAGGLE_KEY") or "").strip()
            except Exception as exc:
                raise RuntimeError(
                    "Durable shot checkpoints require KAGGLE_USERNAME and KAGGLE_KEY "
                    "as environment variables, Kaggle Secrets, or Colab Secrets."
                ) from exc
    if not username or not key:
        raise RuntimeError("Kaggle Secrets KAGGLE_USERNAME and KAGGLE_KEY must both be configured.")
    config_dir = Path.home() / ".kaggle"
    config_dir.mkdir(parents=True, exist_ok=True)
    config_path = config_dir / "kaggle.json"
    config_path.write_text(json.dumps({"username": username, "key": key}))
    config_path.chmod(0o600)
    if shutil.which("kaggle") is None:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "kaggle"],
            check=True, timeout=300,
        )


def _dataset_exists() -> bool:
    result = subprocess.run(
        ["kaggle", "datasets", "list", "-m", "-s", "wan22-six-shot-checkpoints", "-v"],
        text=True, capture_output=True, timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError("Could not query Kaggle checkpoint Dataset: " + result.stderr[-3000:])
    return CHECKPOINT_DATASET_ID.lower() in (result.stdout + result.stderr).lower()


def _checkpoint_auth_available() -> bool:
    """Return False when optional checkpoint credentials are not configured."""
    try:
        _configure_kaggle_cli()
        return True
    except Exception as exc:
        # Checkpoint persistence is optional; never block video generation on it.
        print(
            "DURABLE_CHECKPOINTS_DISABLED="
            + type(exc).__name__ + ": " + str(exc),
            flush=True,
        )
        return False


def restore_checkpoint_dataset(output_dir: Path, receipt_path: Path) -> dict:
    """Restore shot MP4s, final frames and receipt when checkpoint auth is available."""
    if not _checkpoint_auth_available():
        return {
            "dataset": CHECKPOINT_DATASET_ID,
            "restored_shots": [],
            "created": False,
            "durable": False,
            "reason": "KAGGLE_USERNAME/KAGGLE_KEY not configured",
        }
    if not _dataset_exists():
        print("CHECKPOINT_DATASET_EMPTY; first production run will create it.", flush=True)
        return {"dataset": CHECKPOINT_DATASET_ID, "restored_shots": [], "created": False}
    staging = output_dir / ".checkpoint_restore"
    staging.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["kaggle", "datasets", "download", "-d", CHECKPOINT_DATASET_ID, "-p", str(staging), "--unzip", "--force"],
        text=True, capture_output=True, timeout=600,
    )
    if result.returncode != 0:
        raise RuntimeError("Could not restore durable shot checkpoints: " + result.stderr[-5000:])
    manifest_path = staging / "checkpoint-manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("Checkpoint Dataset is missing checkpoint-manifest.json; refusing unverified resume.")
    manifest = json.loads(manifest_path.read_text())
    if receipt_path.name not in manifest.get("files", {}):
        raise RuntimeError("Checkpoint manifest does not include the six-shot receipt; refusing partial resume.")
    restored = []
    for name, expected in manifest.get("files", {}).items():
        source = staging / name
        if not source.is_file() or source.stat().st_size != expected.get("bytes"):
            raise RuntimeError(f"Checkpoint asset missing or size mismatch: {name}")
        actual = sha256_file(source)
        if actual.lower() != str(expected.get("sha256", "")).lower():
            raise RuntimeError(f"Checkpoint asset SHA-256 mismatch: {name}")
        target = output_dir / name
        if not target.exists() or target.stat().st_size != source.stat().st_size or sha256_file(target) != actual:
            shutil.copy2(source, target)
        if name.endswith(".mp4") and source.stat().st_size > 100_000:
            restored.append(name)
    saved_receipt = staging / receipt_path.name
    if saved_receipt.is_file():
        shutil.copy2(saved_receipt, receipt_path)
    print("DURABLE_CHECKPOINTS_RESTORED=" + json.dumps(sorted(restored)), flush=True)
    return {"dataset": CHECKPOINT_DATASET_ID, "restored_shots": sorted(restored), "created": True}


def publish_checkpoint_dataset(output_dir: Path, receipt_path: Path, shot_number: int) -> dict:
    """Version the private checkpoint Dataset when checkpoint auth is available."""
    if not _checkpoint_auth_available():
        print(
            "DURABLE_CHECKPOINT_SKIPPED=" + json.dumps({
                "shot": shot_number,
                "reason": "KAGGLE_USERNAME/KAGGLE_KEY not configured",
            }),
            flush=True,
        )
        return {
            "dataset": CHECKPOINT_DATASET_ID,
            "shot": shot_number,
            "published": False,
            "durable": False,
            "reason": "KAGGLE_USERNAME/KAGGLE_KEY not configured",
        }
    staging = output_dir / ".checkpoint_publish"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    assets = []
    for number in range(1, 7):
        for source in (output_dir / f"shot_{number:02d}.mp4", output_dir / f"shot_{number:02d}_final.png"):
            if source.is_file() and source.stat().st_size > 0:
                shutil.copy2(source, staging / source.name)
                assets.append(source.name)
    shutil.copy2(receipt_path, staging / receipt_path.name)
    manifest_files = {}
    for name in assets + [receipt_path.name]:
        asset = staging / name
        manifest_files[name] = {"bytes": asset.stat().st_size, "sha256": sha256_file(asset)}
    (staging / "checkpoint-manifest.json").write_text(json.dumps({
        "dataset": CHECKPOINT_DATASET_ID, "shot_published": shot_number,
        "created_utc": utc_now(), "files": manifest_files,
    }, indent=2))
    metadata = {
        "title": "Wan22 Six Shot Checkpoints",
        "id": CHECKPOINT_DATASET_ID,
        "licenses": [{"name": "other"}],
        "subtitle": "Private resumable intermediate video and final-frame checkpoints",
        "description": "Private working checkpoints generated by the dataset owner for the Wan 2.2 video project. Not licensed for public redistribution; all rights reserved by the owner."
    }
    (staging / "dataset-metadata.json").write_text(json.dumps(metadata, indent=2))
    message = f"Persist accepted shot {shot_number:02d} of six"
    if _dataset_exists():
        command = ["kaggle", "datasets", "version", "-p", str(staging), "-m", message, "--dir-mode", "zip"]
    else:
        command = ["kaggle", "datasets", "create", "-p", str(staging), "--dir-mode", "zip"]
    result = subprocess.run(command, text=True, capture_output=True, timeout=1800)
    if result.returncode != 0:
        raise RuntimeError("Durable checkpoint Dataset upload failed: " + result.stderr[-6000:])
    response = {"dataset": CHECKPOINT_DATASET_ID, "shot": shot_number, "uploaded_bytes": sum(p.stat().st_size for p in staging.iterdir() if p.is_file()), "command": command[1:3], "stdout": result.stdout[-2000:]}
    print("DURABLE_CHECKPOINT_PUBLISHED=" + json.dumps(response), flush=True)
    return response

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
