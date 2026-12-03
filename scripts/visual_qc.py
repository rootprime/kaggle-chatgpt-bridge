#!/usr/bin/env python3
"""Sample final Shorts, detect obvious visual defects, and create a review sheet."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def ffmpeg_executable() -> str:
    binary = shutil.which("ffmpeg")
    if binary:
        return binary
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError as exc:
        raise RuntimeError("FFmpeg is required; install the system ffmpeg package or imageio-ffmpeg.") from exc


def sample_video(video: Path, work: Path) -> tuple[list[dict], list[Image.Image], float, int]:
    ffmpeg = ffmpeg_executable()
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
            text=True, capture_output=True, check=True
        )
        duration = float(probe.stdout.strip())
    else:
        # imageio-ffmpeg ships ffmpeg but not ffprobe. Decode once and read the
        # final progress timestamp; this works with the bundled binary in CI.
        probe = subprocess.run(
            [ffmpeg, "-v", "error", "-i", str(video), "-map", "0:v:0",
             "-f", "null", "-", "-progress", "pipe:1", "-nostats"],
            text=True, capture_output=True, check=False
        )
        match = re.search(r"out_time=(\\d+):(\\d+):(\\d+(?:\\.\\d+)?)", probe.stdout)
        if not match:
            raise RuntimeError(f"Could not read video duration for {video}: {probe.stderr[-1600:]}")
        hours, minutes, seconds = match.groups()
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    frames_dir = work / video.stem
    frames_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(video),
        "-vf", "fps=1,scale=360:-2", "-q:v", "4", str(frames_dir / "frame_%04d.jpg")
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    paths = sorted(frames_dir.glob("frame_*.jpg"))
    if not paths:
        raise RuntimeError(f"No review frames extracted from {video}")
    records, images = [], []
    previous = None
    freeze_run = 0
    longest_freeze_run = 0
    for index, path in enumerate(paths):
        image = Image.open(path).convert("RGB")
        gray = np.asarray(image.convert("L"), dtype=np.float32)
        mean_luma = float(gray.mean())
        std_luma = float(gray.std())
        dark_fraction = float((gray < 16).mean())
        small = image.resize((180, 320), Image.Resampling.LANCZOS)
        arr = np.asarray(small.convert("L"), dtype=np.float32)
        diff = None if previous is None else float(np.abs(arr - previous).mean())
        if diff is not None and diff < 0.35:
            freeze_run += 1
        else:
            freeze_run = 0
        longest_freeze_run = max(longest_freeze_run, freeze_run)
        records.append({
            "time_seconds": index,
            "mean_luma": round(mean_luma, 2),
            "luma_stddev": round(std_luma, 2),
            "near_black_fraction": round(dark_fraction, 4),
            "mean_abs_diff_from_previous_sample": None if diff is None else round(diff, 3),
            "freeze_run_seconds": freeze_run,
        })
        images.append(image.copy())
        previous = arr
    return records, images, duration, longest_freeze_run


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", action="append", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--contact-sheet", required=True)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    videos = [Path(x).resolve() for x in args.video]
    output = Path(args.output)
    sheet_path = Path(args.contact_sheet)
    all_reports, tiles = [], []
    hard_errors, warnings = [], []

    with tempfile.TemporaryDirectory(prefix="short-visual-qc-") as tmp:
        work = Path(tmp)
        for video in videos:
            if not video.is_file():
                hard_errors.append(f"Missing video: {video}")
                continue
            records, images, duration, longest_freeze = sample_video(video, work)
            # Ignore fade-in/out edges when flagging black frames.
            interior = [x for x in records if 1.5 <= x["time_seconds"] <= duration - 1.5]
            black = [x["time_seconds"] for x in interior if x["mean_luma"] < 8 and x["near_black_fraction"] > 0.92]
            low_detail = [x["time_seconds"] for x in records if x["luma_stddev"] < 8]
            if black:
                warnings.append(f"{video.name}: near-black interior samples at {black}")
            if longest_freeze >= 5:
                warnings.append(f"{video.name}: possible freeze/static hold lasting at least {longest_freeze} sampled seconds")
            if len(low_detail) >= max(4, len(records) // 3):
                warnings.append(f"{video.name}: many low-detail/low-contrast samples; inspect for washed-out or empty frames")
            if len(records) < 15:
                warnings.append(f"{video.name}: only {len(records)} samples; expected a 15-60 second Short")
            all_reports.append({
                "video": str(video),
                "duration_seconds": round(duration, 2),
                "sample_count": len(records),
                "samples": records,
                "near_black_interior_seconds": black,
                "longest_freeze_run_seconds": longest_freeze,
                "low_detail_sample_seconds": low_detail,
                "human_review_required": True,
            })
            for index, image in enumerate(images):
                thumb = image.copy()
                thumb.thumbnail((180, 320))
                tiles.append((f"{video.name} · {index:02d}s", thumb))

    if not all_reports:
        hard_errors.append("No videos could be analyzed.")
    cols = 4
    cell_w, cell_h = 200, 354
    rows = max(1, (len(tiles) + cols - 1) // cols)
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (18, 22, 30))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 12)
    except OSError:
        font = ImageFont.load_default()
    for i, (label, image) in enumerate(tiles):
        x, y = (i % cols) * cell_w, (i // cols) * cell_h
        sheet.paste(image, (x + 10, y + 6))
        draw.text((x + 10, y + 330), label[:30], fill=(245, 245, 245), font=font)
    sheet_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(sheet_path, quality=90)

    status = "VISUAL_QC_BLOCKED" if hard_errors else ("VISUAL_WARNINGS_HUMAN_REVIEW_REQUIRED" if warnings else "VISUAL_SCREENING_PASSED_HUMAN_REVIEW_REQUIRED")
    report = {
        "schema_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "publication_approval": False,
        "videos": all_reports,
        "warnings": warnings,
        "hard_errors": hard_errors,
        "contact_sheet": str(sheet_path),
        "limitations": [
            "Frame sampling detects obvious black/frozen/low-detail issues only.",
            "It does not verify story coherence, character identity, anatomy, subtitle accuracy/readability, factual correctness or licensing.",
            "A human must inspect the contact sheet and full-speed videos before approval.",
        ],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": status, "video_count": len(all_reports),
        "sample_count": sum(x["sample_count"] for x in all_reports),
        "warnings": warnings, "hard_errors": hard_errors,
        "contact_sheet": str(sheet_path),
    }, indent=2))
    return 1 if hard_errors or (args.strict and warnings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
