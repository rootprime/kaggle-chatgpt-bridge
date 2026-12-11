#!/usr/bin/env python3
"""Heuristic composition-diversity screen for six-shot vertical video projects.

This is deliberately a screening gate, not a vision-model claim: it measures
coarse warm-tone occupancy and spatial edge layout at each shot midpoint. Any
flag requires human review; passing never grants publication approval.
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


def extract_midpoint(video: Path, destination: Path) -> None:
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
        text=True, capture_output=True, check=True,
    )
    duration = float(probe.stdout.strip())
    if duration <= 0:
        raise ValueError(f"Invalid duration for {video}")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{duration / 2:.3f}",
         "-i", str(video), "-frames:v", "1", "-vf", "scale=320:568",
         str(destination)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )


def frame_metrics(path: Path) -> dict:
    image = Image.open(path).convert("RGB").resize((160, 284), Image.Resampling.LANCZOS)
    rgb = np.asarray(image, dtype=np.float32) / 255.0
    maximum = rgb.max(axis=2)
    minimum = rgb.min(axis=2)
    delta = maximum - minimum
    red, green, blue = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    hue = np.zeros(maximum.shape, dtype=np.float32)
    valid = delta > 1e-6
    mask = (maximum == red) & valid
    hue[mask] = ((green[mask] - blue[mask]) / delta[mask]) % 6
    mask = (maximum == green) & valid
    hue[mask] = (blue[mask] - red[mask]) / delta[mask] + 2
    mask = (maximum == blue) & valid
    hue[mask] = (red[mask] - green[mask]) / delta[mask] + 4
    hue /= 6.0
    saturation = np.divide(delta, maximum, out=np.zeros_like(delta), where=maximum > 0)
    # A deliberately broad warm/skin-colour proxy. It is not face detection and
    # can be fooled by warm lighting, clothing, backgrounds or art direction.
    warm_proxy = (hue < 0.12) & (saturation > 0.12) & (saturation < 0.78) & (maximum > 0.35)

    gray = np.asarray(image.convert("L"), dtype=np.float32) / 255.0
    gy, gx = np.gradient(gray)
    edge = np.sqrt(gx * gx + gy * gy)
    h, w = edge.shape
    grid = []
    for row in range(4):
        for col in range(4):
            tile = edge[row * h // 4:(row + 1) * h // 4,
                        col * w // 4:(col + 1) * w // 4]
            grid.append(float(tile.mean()))
    grid = np.asarray(grid, dtype=np.float32)
    norm = float(np.linalg.norm(grid))
    if norm:
        grid /= norm
    return {
        "warm_tone_occupancy_proxy": round(float(warm_proxy.mean()), 4),
        "edge_energy_grid_4x4": [round(float(x), 4) for x in grid],
    }


def analyze(metrics: list[dict], expected_shots: int = 6) -> dict:
    warnings = []
    if len(metrics) != expected_shots:
        warnings.append(f"Expected {expected_shots} shot midpoint frames; received {len(metrics)}.")
    if len(metrics) == expected_shots:
        warm = [float(item["warm_tone_occupancy_proxy"]) for item in metrics]
        # Multiple extreme warm-colour occupancy frames are a useful warning
        # for repeated face-dominant framing in the same illustrated character.
        extreme = [index + 1 for index, value in enumerate(warm) if value >= 0.22]
        if len(extreme) >= 2:
            warnings.append(
                "Possible repeated face-dominant close-ups: warm-tone occupancy proxy "
                f"exceeded 0.22 in shots {extreme}. Inspect the contact sheet; this is not face detection."
            )
        # Quantize the proxy only as a coarse diversity signal. The script never
        # declares the story or composition semantically correct.
        bands = {int(value / 0.08) for value in warm}
        if len(bands) < 3:
            warnings.append(
                "Shot midpoint frames occupy fewer than three warm-tone coverage bands; "
                "composition scale may be repetitive."
            )
        vectors = [np.asarray(item["edge_energy_grid_4x4"], dtype=np.float32) for item in metrics]
        similar_pairs = []
        for left in range(len(vectors)):
            for right in range(left + 1, len(vectors)):
                similarity = float(np.dot(vectors[left], vectors[right]))
                if similarity >= 0.985:
                    similar_pairs.append([left + 1, right + 1, round(similarity, 4)])
        if similar_pairs:
            warnings.append(
                "Near-identical coarse edge layouts detected for shot pairs "
                f"{[[pair[0], pair[1]] for pair in similar_pairs]}."
            )
    return {
        "schema_version": 1,
        "status": "COMPOSITION_DIVERSITY_FLAGGED" if warnings else "COMPOSITION_SCREEN_NO_OBVIOUS_FLAGS",
        "publication_approval": False,
        "human_visual_review_required": True,
        "shot_count": len(metrics),
        "shot_metrics": metrics,
        "warnings": warnings,
        "limitations": [
            "Warm-tone occupancy is only a coarse proxy; it is not face detection or semantic scene understanding.",
            "Edge-layout similarity can miss repeated scenes with different poses and can flag legitimately similar compositions.",
            "A no-flags result is not proof of distinct actions, correct continuity, anatomy, story coherence or licensing.",
            "Inspect the full-speed videos and contact sheet before any publication decision.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shot", action="append", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    shots = [Path(value).resolve() for value in args.shot]
    output = Path(args.output)
    metrics = []
    with tempfile.TemporaryDirectory(prefix="shot-composition-qc-") as tmp:
        root = Path(tmp)
        for index, shot in enumerate(shots, 1):
            if not shot.is_file():
                raise FileNotFoundError(shot)
            frame = root / f"shot_{index}.jpg"
            extract_midpoint(shot, frame)
            metrics.append(frame_metrics(frame))
    report = analyze(metrics)
    report["created_at_utc"] = datetime.now(timezone.utc).isoformat()
    report["shots"] = [str(path) for path in shots]
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in (
        "status", "shot_count", "warnings", "human_visual_review_required"
    )}, indent=2))
    # This is a review gate, not a production-killing gate: flagged output is
    # preserved for inspection and remains ineligible for publication.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
