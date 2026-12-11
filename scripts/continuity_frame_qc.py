#!/usr/bin/env python3
"""Compare each conditioning image with the first decoded frame of its generated shot.

This is an image-similarity diagnostic, not proof of semantic identity or correct
motion. Diffusion video models may intentionally alter the first frame; all
results therefore require human review and never grant publication approval.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image


def extract_first_frame(video: Path, destination: Path) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(video), "-frames:v", "1",
         "-vf", "scale=256:456", str(destination)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )


def compare_images(reference: Path, generated: Path) -> dict:
    ref = Image.open(reference).convert("L").resize((128, 228), Image.Resampling.LANCZOS)
    out = Image.open(generated).convert("L").resize((128, 228), Image.Resampling.LANCZOS)
    a = np.asarray(ref, dtype=np.float32) / 255.0
    b = np.asarray(out, dtype=np.float32) / 255.0
    mae = float(np.mean(np.abs(a - b)))
    mean_a, mean_b = float(a.mean()), float(b.mean())
    var_a, var_b = float(a.var()), float(b.var())
    covariance = float(np.mean((a - mean_a) * (b - mean_b)))
    c1, c2 = 0.01 ** 2, 0.03 ** 2
    ssim = ((2 * mean_a * mean_b + c1) * (2 * covariance + c2)) / (
        (mean_a ** 2 + mean_b ** 2 + c1) * (var_a + var_b + c2)
    )
    return {
        "ssim_global_luminance": round(float(ssim), 4),
        "mean_absolute_error": round(mae, 4),
    }


def analyze(pairs: list[dict], ssim_floor: float = 0.35, mae_ceiling: float = 0.28) -> dict:
    warnings = []
    for item in pairs:
        if item["ssim_global_luminance"] < ssim_floor or item["mean_absolute_error"] > mae_ceiling:
            warnings.append(
                f"Shot {item['shot']}: first frame differs substantially from its conditioning image "
                f"(SSIM={item['ssim_global_luminance']}, MAE={item['mean_absolute_error']})."
            )
    return {
        "schema_version": 1,
        "status": "CONTINUITY_CHECK_FLAGGED" if warnings else "CONTINUITY_SIMILARITY_SCREEN_NO_OBVIOUS_FLAGS",
        "publication_approval": False,
        "human_visual_review_required": True,
        "pair_count": len(pairs),
        "pairs": pairs,
        "warnings": warnings,
        "thresholds": {"ssim_global_luminance_floor": ssim_floor, "mean_absolute_error_ceiling": mae_ceiling},
        "limitations": [
            "Global grayscale similarity is sensitive to camera motion, lighting and generated scene changes.",
            "A high score does not prove character identity, exact pixel continuity, correct action or temporal smoothness.",
            "A low score may be legitimate model behavior; inspect the first seconds of every shot.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pair", action="append", nargs=3, metavar=("SHOT", "REFERENCE_IMAGE", "VIDEO"), required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    results = []
    with tempfile.TemporaryDirectory(prefix="shot-continuity-qc-") as tmp:
        root = Path(tmp)
        for shot_text, reference_text, video_text in args.pair:
            shot = int(shot_text)
            reference, video = Path(reference_text).resolve(), Path(video_text).resolve()
            if not reference.is_file() or not video.is_file():
                raise FileNotFoundError(f"Shot {shot}: missing conditioning image or generated video.")
            first = root / f"shot_{shot}_first.png"
            extract_first_frame(video, first)
            results.append({"shot": shot, "reference_image": str(reference), "video": str(video), **compare_images(reference, first)})
    report = analyze(results)
    report["created_at_utc"] = datetime.now(timezone.utc).isoformat()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("status", "pair_count", "warnings")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
