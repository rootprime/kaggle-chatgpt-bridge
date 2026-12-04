#!/usr/bin/env python3
"""Fail-closed validator for narration entering the Shorts production pipeline."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


REQUIRED_PERMISSIONS = (
    "source_speaker_recording",
    "voice_conversion",
    "target_voice_use",
    "publication",
)


def load_authorization(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"Cannot read authorization manifest: {exc}") from exc
    if data.get("source_type") != "human_performance":
        raise ValueError("Narration source_type must be human_performance; TTS/synthetic fallback is prohibited.")
    missing = [key for key in REQUIRED_PERMISSIONS if data.get(key) is not True]
    if missing:
        raise ValueError("Missing explicit permissions: " + ", ".join(missing))
    if not data.get("asset_id"):
        raise ValueError("Authorization manifest must include a non-identifying asset_id.")
    return data


def probe_audio(path: Path) -> dict:
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,sample_rate,channels:format=duration,size",
        "-of", "json", str(path),
    ]
    result = subprocess.run(cmd, check=True, capture_output=True, text=True)
    data = json.loads(result.stdout)
    if not data.get("streams"):
        raise ValueError("No audio stream found.")
    return data


def measure_peak(path: Path) -> float:
    cmd = ["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"]
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    output = result.stderr
    match = re.search(r"max_volume:\\s*(-?[0-9.]+) dB", output)
    if not match:
        raise ValueError("FFmpeg could not measure sample peak.")
    return float(match.group(1))


def validate(audio: Path, manifest: Path) -> dict:
    if not audio.is_file() or audio.stat().st_size == 0:
        raise ValueError("Narration file is missing or empty.")
    authorization = load_authorization(manifest)
    data = probe_audio(audio)
    stream = data["streams"][0]
    duration = float(data["format"]["duration"])
    sample_rate = int(stream["sample_rate"])
    channels = int(stream["channels"])
    if not 5 <= duration <= 180:
        raise ValueError(f"Narration duration must be 5–180 seconds; got {duration:.2f}s.")
    if sample_rate not in (44100, 48000):
        raise ValueError(f"Unsupported sample rate: {sample_rate}.")
    if channels not in (1, 2):
        raise ValueError(f"Unsupported channel count: {channels}.")
    peak = measure_peak(audio)
    if peak > -0.1:
        raise ValueError(f"Sample peak too close to clipping: {peak:.2f} dBFS.")
    return {
        "status": "PASS",
        "asset_id": authorization["asset_id"],
        "duration_seconds": round(duration, 3),
        "codec": stream.get("codec_name"),
        "sample_rate_hz": sample_rate,
        "channels": channels,
        "sample_peak_dbfs": peak,
        "permissions_verified": list(REQUIRED_PERMISSIONS),
        "human_review_required": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", required=True, type=Path)
    parser.add_argument("--authorization-manifest", required=True, type=Path)
    parser.add_argument("--report", type=Path, default=Path("audio_contract_report.json"))
    args = parser.parse_args()
    try:
        report = validate(args.audio, args.authorization_manifest)
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 0
    except Exception as exc:
        print(f"AUDIO CONTRACT FAIL: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
