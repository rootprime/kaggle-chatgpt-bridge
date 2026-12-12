"""Validate dual LTX worker credentials, Space access, and account quota.

This is a preflight only: it never submits a Gradio generation job.
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from huggingface_hub import HfApi
from scripts.ltx25_gradio_adapter import LTX25GradioAdapter
from scripts.shot_scheduler import ShotScheduler, load_worker_registry


def main() -> int:
    raw = os.environ.get("LTX_WORKER_REGISTRY_JSON", "").strip()
    if not raw:
        raise SystemExit("LTX_WORKER_REGISTRY_JSON is missing.")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"LTX_WORKER_REGISTRY_JSON is invalid JSON: {exc}") from exc

    with tempfile.TemporaryDirectory() as tmp:
        registry_path = Path(tmp) / "workers.json"
        registry_path.write_text(json.dumps(payload), encoding="utf-8")
        workers = load_worker_registry(registry_path)

    if len(workers) < 2:
        raise SystemExit("Dual-worker preflight requires at least two workers.")

    credentials = {
        worker.credential_env: os.environ.get(worker.credential_env, "")
        for worker in workers
    }
    missing = sorted(name for name, value in credentials.items() if not value)
    if missing:
        raise SystemExit("Missing worker credentials: " + ", ".join(missing))

    adapters = {
        worker.worker_id: LTX25GradioAdapter(space=worker.space)
        for worker in workers
    }
    # Reuse scheduler policy checks for duplicate credentials and allocation identity.
    ShotScheduler(workers, adapters, credentials)

    results = []
    for worker in workers:
        token = credentials[worker.credential_env]
        try:
            info = HfApi(token=token).space_info(repo_id=worker.space)
            remaining = adapters[worker.worker_id].check_quota(token)
        except Exception as exc:
            raise SystemExit(
                f"Worker {worker.worker_id} preflight failed for {worker.space}: "
                f"{type(exc).__name__}: {exc}"
            ) from exc
        result = {
            "worker_id": worker.worker_id,
            "allocation_id": worker.allocation_id,
            "authorization_basis": worker.authorization_basis,
            "space": worker.space,
            "space_sdk": getattr(info, "sdk", None),
            "quota_remaining": remaining,
            "status": "PREFLIGHT_PASSED",
        }
        results.append(result)
        print(json.dumps(result, sort_keys=True))

    print(json.dumps({
        "status": "DUAL_WORKER_PREFLIGHT_PASSED",
        "workers_checked": len(results),
        "generation_submitted": False,
        "note": "Account quota and Space access were checked. Space-specific run caps can still reject a later generation request."
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
