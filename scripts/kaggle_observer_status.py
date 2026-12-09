#!/usr/bin/env python3
"""Classify Kaggle observer evidence without trusting stale COMPLETE scheduler state."""
import argparse
import json
from pathlib import Path


def classify(state: str, receipt_path: Path, video_dir: Path) -> dict:
    receipt = None
    receipt_error = None
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        receipt_error = "pipeline receipt missing"
    except (OSError, json.JSONDecodeError) as exc:
        receipt_error = f"pipeline receipt unreadable: {exc}"

    shot_count = receipt.get("shot_count") if isinstance(receipt, dict) else None
    if shot_count not in (2, 6):
        shot_count = None
    expected_status = {
        2: "WAN22_TWO_SHOT_CONTINUITY_SUCCESS",
        6: "WAN22_SIX_SHOT_SUCCESS",
    }.get(shot_count)
    expected_video = {
        2: "wan22_2shot_continuity_test.mp4",
        6: "wan22_six_shot_final.mp4",
    }.get(shot_count)
    video_path = video_dir / expected_video if expected_video else None
    video_bytes = video_path.stat().st_size if video_path and video_path.is_file() else 0
    successful_shots = sorted({
        item.get("shot") for item in (receipt or {}).get("shots", [])
        if isinstance(item, dict) and item.get("status") == "SUCCESS"
    })
    required_shots = list(range(1, shot_count + 1)) if shot_count else []
    verified = bool(
        state == "COMPLETE"
        and receipt
        and receipt.get("status") == expected_status
        and required_shots
        and all(number in successful_shots for number in required_shots)
        and receipt.get("output") == expected_video
        and video_bytes >= 100_000
    )
    reasons = []
    if state != "COMPLETE":
        reasons.append(f"scheduler state is {state}, not COMPLETE")
    if receipt_error:
        reasons.append(receipt_error)
    if receipt and receipt.get("status") != expected_status:
        reasons.append(f"receipt status is {receipt.get('status')!r}, expected {expected_status!r}")
    if required_shots and not all(number in successful_shots for number in required_shots):
        reasons.append(f"successful shot checkpoints incomplete: {successful_shots}")
    if expected_video and receipt and receipt.get("output") != expected_video:
        reasons.append(f"receipt output is {receipt.get('output')!r}, expected {expected_video!r}")
    if not video_path or video_bytes < 100_000:
        reasons.append("expected MP4 missing or smaller than 100000 bytes")
    return {
        "schema": "kaggle-observer-artifact-status-v1",
        "scheduler_state": state,
        "execution_verified": verified,
        "production_execution_verified": verified and shot_count == 6,
        "shot_count": shot_count,
        "receipt_path": str(receipt_path),
        "receipt_status": receipt.get("status") if receipt else None,
        "successful_shots": successful_shots,
        "expected_video": expected_video,
        "video_path": str(video_path) if video_path else None,
        "video_bytes": video_bytes,
        "publication_approval": False,
        "reasons": [] if verified else reasons,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--video-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = classify(args.state, args.receipt, args.video_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
