"""Bounded smoke test for a user's Lightning AI free GPU allowance.

This does not generate media or submit a background job. It requests one
interruptible T4 Studio for at most 120 seconds, checks the GPU, then stops it.
"""
from __future__ import annotations

import os
import sys
from lightning_sdk import Machine, Studio


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Missing required GitHub Actions secret: {name}")
    return value


def main() -> int:
    required("LIGHTNING_USER_ID")
    required("LIGHTNING_API_KEY")
    teamspace = required("LIGHTNING_TEAMSPACE")

    # Teamspace must be the Lightning owner/teamspace slug, not an API key.
    if "/" not in teamspace:
        raise SystemExit(
            "LIGHTNING_TEAMSPACE must be the owner/teamspace slug shown in Lightning AI."
        )

    studio = Studio(
        name="yt-short-free-gpu-probe",
        teamspace=teamspace,
        create_ok=True,
    )
    started = False
    try:
        print("Requesting one interruptible NVIDIA T4 allocation, max 120 seconds.")
        studio.start(
            machine=Machine.T4,
            interruptible=True,
            max_runtime=120,
        )
        started = True
        output = studio.run(
            "nvidia-smi --query-gpu=name,memory.total --format=csv,noheader"
        )
        if not output.strip():
            raise RuntimeError("nvidia-smi returned no GPU details.")
        print("GPU allocation verified:")
        print(output.strip())
        print("PASS: Lightning AI supplied a T4. No video generation was launched.")
        return 0
    finally:
        if started:
            try:
                studio.stop()
                print("Studio stopped; GPU allocation released.")
            except Exception as exc:
                print(f"WARNING: Studio stop returned an error: {type(exc).__name__}: {exc}")
                print("Check the Lightning dashboard and stop the Studio if it is still active.")
