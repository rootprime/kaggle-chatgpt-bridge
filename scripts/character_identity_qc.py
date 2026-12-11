#!/usr/bin/env python3
"""Build a face-detector-free founder identity review pack for six-shot videos.

This tool deliberately does not claim to recognize identity. It samples each
shot at 25/50/75%, places those frames beside the canonical character reference,
and emits explicit human-review warnings for visual drift checks.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def duration_seconds(video: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
        text=True, capture_output=True, check=True,
    )
    duration = float(result.stdout.strip())
    if duration <= 0:
        raise ValueError(f"Invalid video duration: {video}")
    return duration


def extract_frame(video: Path, timestamp: float, destination: Path) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{timestamp:.3f}",
         "-i", str(video), "-frames:v", "1", "-vf", "scale=240:427",
         str(destination)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )


def review_checklist() -> list[str]:
    return [
        "Hair: tousled black hairstyle and overall silhouette remain consistent.",
        "Facial hair: light stubble remains consistent; no unexplained clean-shaven/heavy-beard changes.",
        "Face: eye shape, brows, nose, jawline and apparent age remain recognizably consistent.",
        "Wardrobe: dark navy three-piece suit, white shirt and black tie remain consistent.",
        "Character: no unexplained face, body-proportion or style substitution between shots.",
        "Inspect all sampled frames and full-speed footage; samples can miss brief drift.",
    ]


def build_report(reference: Path, shots: list[Path], samples: list[dict], contact_sheet: Path) -> dict:
    warnings = [
        "Automated identity recognition is intentionally not claimed; no face detector or pixel-similarity score can establish this illustrated character's identity.",
        "Human review is required for hair, light stubble, facial structure, navy three-piece suit, white shirt and black tie across every shot.",
        "Three samples per shot can miss brief identity drift; inspect the complete videos as well as the contact sheet.",
    ]
    if len(shots) != 6 or len(samples) != 18:
        warnings.append(f"Expected six shots and 18 sampled frames; received {len(shots)} shots and {len(samples)} samples.")
    return {
        "schema_version": 1,
        "status": "CHARACTER_IDENTITY_REVIEW_REQUIRED",
        "automated_identity_verification": False,
        "publication_approval": False,
        "human_visual_review_required": True,
        "canonical_reference": str(reference),
        "shot_count": len(shots),
        "samples_per_shot": 3,
        "sample_positions": ["25%", "50%", "75%"],
        "samples": samples,
        "contact_sheet": str(contact_sheet),
        "review_checklist": review_checklist(),
        "warnings": warnings,
        "limitations": [
            "This is a visual evidence pack, not an identity classifier.",
            "It does not infer identity from face geometry, colour histograms or generic image similarity.",
            "A reviewer must compare every shot against the supplied canonical founder reference.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", required=True)
    parser.add_argument("--shot", action="append", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--contact-sheet", required=True)
    args = parser.parse_args()
    reference = Path(args.reference).resolve()
    shots = [Path(value).resolve() for value in args.shot]
    output = Path(args.output)
    contact_sheet = Path(args.contact_sheet)
    if not reference.is_file():
        raise FileNotFoundError(reference)
    if any(not path.is_file() for path in shots):
        raise FileNotFoundError("One or more shot videos are missing.")

    samples = []
    with tempfile.TemporaryDirectory(prefix="character-identity-review-") as tmp:
        root = Path(tmp)
        tiles: list[tuple[str, Image.Image]] = []
        ref_image = Image.open(reference).convert("RGB")
        ref_tile = Image.new("RGB", (240, 455), "white")
        ref_thumb = ref_image.copy()
        ref_thumb.thumbnail((230, 427), Image.Resampling.LANCZOS)
        ref_tile.paste(ref_thumb, ((240-ref_thumb.width)//2, 20))
        ImageDraw.Draw(ref_tile).text((6, 4), "CANONICAL FOUNDER", fill="black")
        tiles.append(("reference", ref_tile))
        for index, video in enumerate(shots, 1):
            duration = duration_seconds(video)
            for label, fraction in (("25%", 0.25), ("50%", 0.50), ("75%", 0.75)):
                frame_path = root / f"shot_{index}_{label[:-1]}.jpg"
                timestamp = duration * fraction
                extract_frame(video, timestamp, frame_path)
                if not frame_path.is_file():
                    raise RuntimeError(f"Frame extraction failed: {frame_path}")
                samples.append({
                    "shot": index, "position": label,
                    "timestamp_seconds": round(timestamp, 3),
                    "video": str(video),
                })
                tile = Image.new("RGB", (240, 455), "white")
                frame = Image.open(frame_path).convert("RGB")
                frame.thumbnail((240, 427), Image.Resampling.LANCZOS)
                tile.paste(frame, ((240-frame.width)//2, 20))
                ImageDraw.Draw(tile).text((6, 4), f"SHOT {index} · {label}", fill="black")
                tiles.append((f"{index}-{label}", tile))

        columns = 4
        rows = (len(tiles) + columns - 1) // columns
        sheet = Image.new("RGB", (columns * 240, rows * 455), "#d8d8d8")
        for index, (_, tile) in enumerate(tiles):
            sheet.paste(tile, ((index % columns) * 240, (index // columns) * 455))
        contact_sheet.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(contact_sheet, quality=92)

    report = build_report(reference, shots, samples, contact_sheet)
    report["created_at_utc"] = datetime.now(timezone.utc).isoformat()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "shot_count": report["shot_count"],
        "sample_count": len(samples),
        "automated_identity_verification": False,
        "contact_sheet": str(contact_sheet),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
