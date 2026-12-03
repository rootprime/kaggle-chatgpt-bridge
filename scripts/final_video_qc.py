#!/usr/bin/env python3
"""Normalize and technically validate the two Shorts before human review.

This script deliberately does not publish anything. It produces 1080x1920,
30 fps H.264/AAC review masters plus a machine-readable QC manifest.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path

PACKAGE = Path("package")
TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920
TARGET_FPS = 30
MIN_DURATION = 15.0
MAX_DURATION = 60.0


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, check=True, text=True, capture_output=True)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def probe(path: Path) -> dict:
    result = run([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels",
        "-of", "json", str(path),
    ])
    data = json.loads(result.stdout)
    data["video_streams"] = [s for s in data.get("streams", []) if s.get("codec_type") == "video"]
    data["audio_streams"] = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if len(data["video_streams"]) != 1:
        raise ValueError(f"{path}: expected exactly one video stream")
    if len(data["audio_streams"]) != 1:
        raise ValueError(f"{path}: expected exactly one audio stream")
    return data


def audio_levels(path: Path) -> tuple[float, float]:
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
        text=True, capture_output=True, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Audio analysis failed for {path}: {result.stderr[-1200:]}")
    mean = re.search(r"mean_volume:\s*(-?inf|-?[0-9.]+) dB", result.stderr)
    peak = re.search(r"max_volume:\s*(-?inf|-?[0-9.]+) dB", result.stderr)
    if not mean or not peak:
        raise ValueError(f"{path}: FFmpeg did not report audio levels")
    def number(match: re.Match[str]) -> float:
        return float("-inf") if match.group(1) == "-inf" else float(match.group(1))
    return number(mean), number(peak)


def normalize_one(key: str, source: Path, destination: Path) -> dict:
    if not source.is_file() or source.stat().st_size == 0:
        raise FileNotFoundError(f"Missing or empty input video: {source}")

    source_info = probe(source)
    source_duration = float(source_info["format"]["duration"])
    if not MIN_DURATION <= source_duration <= MAX_DURATION:
        raise ValueError(f"{source}: duration {source_duration:.2f}s is outside {MIN_DURATION:.0f}-{MAX_DURATION:.0f}s")
    source_video = source_info["video_streams"][0]
    source_audio = source_info["audio_streams"][0]

    destination.parent.mkdir(parents=True, exist_ok=True)
    run([
        "ffmpeg", "-hide_banner", "-y", "-i", str(source),
        "-map", "0:v:0", "-map", "0:a:0",
        "-vf",
        "scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos,"
        "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p",
        "-af", "aresample=48000,loudnorm=I=-16:TP=-1.5:LRA=11",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-shortest", "-movflags", "+faststart", str(destination),
    ])

    final_info = probe(destination)
    video = final_info["video_streams"][0]
    audio = final_info["audio_streams"][0]
    duration = float(final_info["format"]["duration"])
    fps = float(Fraction(video["r_frame_rate"]))

    checks = {
        "resolution_1080x1920": (int(video.get("width", 0)), int(video.get("height", 0))) == (TARGET_WIDTH, TARGET_HEIGHT),
        "video_h264": video.get("codec_name") == "h264",
        "audio_aac": audio.get("codec_name") == "aac",
        "fps_30": abs(fps - TARGET_FPS) < 0.01,
        "audio_48khz": audio.get("sample_rate") == "48000",
        "duration_15_to_60_seconds": MIN_DURATION <= duration <= MAX_DURATION,
        "duration_preserved": abs(duration - source_duration) <= 0.75,
    }
    mean_db, peak_db = audio_levels(destination)
    checks["audio_not_silent"] = peak_db > -55.0
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise ValueError(f"{key} failed QC: {', '.join(failed)}")

    return {
        "key": key,
        "source_file": str(source),
        "source_sha256": sha256(source),
        "source_resolution": f"{source_video.get('width')}x{source_video.get('height')}",
        "source_video_codec": source_video.get("codec_name"),
        "source_audio_codec": source_audio.get("codec_name"),
        "final_file": str(destination),
        "final_sha256": sha256(destination),
        "size_bytes": destination.stat().st_size,
        "duration_seconds": round(duration, 3),
        "resolution": f"{video['width']}x{video['height']}",
        "video_codec": video["codec_name"],
        "fps": round(fps, 3),
        "audio_codec": audio["codec_name"],
        "audio_sample_rate": int(audio["sample_rate"]),
        "audio_channels": int(audio["channels"]),
        "audio_mean_volume_db": round(mean_db, 2),
        "audio_peak_volume_db": round(peak_db, 2),
        "checks": checks,
    }


def main() -> None:
    items = [
        ("short01", PACKAGE / "short01_polished.mp4", PACKAGE / "short01_final.mp4"),
        ("short02", PACKAGE / "short02_polished.mp4", PACKAGE / "short02_final.mp4"),
    ]
    reports = []
    for key, source, destination in items:
        metadata_path = PACKAGE / f"{key}_youtube_metadata.json"
        if not metadata_path.is_file():
            raise FileNotFoundError(f"Missing YouTube draft metadata: {metadata_path}")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if not metadata.get("title") or metadata.get("visibility") != "DRAFT_NOT_PUBLISHED":
            raise ValueError(f"{metadata_path}: title missing or publication state is not draft")
        reports.append(normalize_one(key, source, destination))

    if reports[0]["final_sha256"] == reports[1]["final_sha256"]:
        raise ValueError("The two Shorts are byte-identical; independent outputs are required.")

    manifest = {
        "status": "TECHNICAL_QC_PASSED_HUMAN_REVIEW_REQUIRED",
        "publication_state": "DRAFT_NOT_PUBLISHED",
        "short_count": len(reports),
        "target": {
            "resolution": "1080x1920",
            "fps": TARGET_FPS,
            "video_codec": "h264",
            "audio_codec": "aac",
            "duration_seconds": [MIN_DURATION, MAX_DURATION],
        },
        "human_visual_review_required": True,
        "content_fact_check_required": True,
        "asset_license_and_attribution_review_required": True,
        "note": "Technical checks do not establish factual accuracy, visual quality, voice consent, or asset licensing.",
        "shorts": reports,
    }
    output = PACKAGE / "production_manifest.json"
    output.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    print(f"PASS: both independent Shorts normalized and validated. Manifest: {output}")


if __name__ == "__main__":
    main()
