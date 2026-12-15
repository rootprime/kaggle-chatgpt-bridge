#!/usr/bin/env python3
"""Classify Kaggle observer evidence without trusting stale COMPLETE scheduler state."""
import argparse
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def inspect_mp4(path: Path) -> tuple[dict | None, str | None]:
    """Fail closed unless ffprobe can decode and identify the expected portrait H.264 MP4."""
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
                "-of", "json", str(path),
            ],
            check=True, capture_output=True, text=True, timeout=30,
        )
        probe = json.loads(result.stdout)
        video_streams = [
            stream for stream in probe.get("streams", [])
            if stream.get("codec_type") == "video"
        ]
        if not video_streams:
            return None, "ffprobe found no video stream"
        video = video_streams[0]
        duration = float(probe.get("format", {}).get("duration", 0))
        expected_duration = (22.0, 26.5)
        checks = {
            "codec_h264": video.get("codec_name") == "h264",
            "portrait_480x832": video.get("width") == 480 and video.get("height") == 832,
            "frame_rate_24fps": video.get("r_frame_rate") == "24/1",
            "duration_in_range": expected_duration[0] <= duration <= expected_duration[1],
        }
        details = {
            "codec": video.get("codec_name"),
            "width": video.get("width"),
            "height": video.get("height"),
            "r_frame_rate": video.get("r_frame_rate"),
            "duration_seconds": duration,
            "checks": checks,
        }
        failed = [name for name, passed in checks.items() if not passed]
        if failed:
            return details, "MP4 validation failed: " + ", ".join(failed)
        return details, None
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError) as exc:
        return None, f"ffprobe could not validate MP4: {exc}"


def classify(state: str, receipt_path: Path, video_dir: Path, kernel_log_path: Path | None = None, observed_at: str | None = None) -> dict:
    receipt = None
    receipt_error = None
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        receipt_error = "pipeline receipt missing"
    except (OSError, json.JSONDecodeError) as exc:
        receipt_error = f"pipeline receipt unreadable: {exc}"

    kernel_failure = None
    kernel_finished_utc = None
    kernel_log_age_seconds = None
    stale_kernel_log = False
    if kernel_log_path:
        try:
            log_text = kernel_log_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log_text = ""
            kernel_failure = {"code": "KERNEL_LOG_UNREADABLE", "detail": str(exc)}
        finished_match = re.search(r"finished_utc.{0,40}?([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.+-]+Z?)", log_text)
        if finished_match:
            kernel_finished_utc = finished_match.group(1)
            if observed_at:
                try:
                    finished = datetime.fromisoformat(kernel_finished_utc.replace("Z", "+00:00"))
                    observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
                    kernel_log_age_seconds = max(0, int((observed - finished).total_seconds()))
                    stale_kernel_log = kernel_log_age_seconds > 900
                except ValueError:
                    kernel_failure = {"code": "KERNEL_FINISH_TIME_UNPARSEABLE", "detail": kernel_finished_utc}
        if log_text and kernel_failure is None:
            patterns = [
                ("GPU_UNAVAILABLE", "Kaggle GPU unavailable"),
                ("CREDENTIALS_UNAVAILABLE", "KAGGLE_USERNAME and KAGGLE_KEY must be configured"),
                ("CUDA_INITIALIZATION_FAILED", "CUDA initialization"),
            ]
            for code, phrase in patterns:
                if phrase.casefold() in log_text.casefold():
                    kernel_failure = {"code": code, "detail": phrase}
                    break
            if kernel_failure is None and state == "TERMINAL":
                kernel_failure = {"code": "KERNEL_TERMINAL_UNCLASSIFIED", "detail": "Kernel entered terminal error/cancel state; inspect kernel log."}

    shot_count = receipt.get("shot_count") if isinstance(receipt, dict) else None
    if shot_count != 6:
        shot_count = None
    expected_status = "WAN22_SIX_SHOT_SUCCESS" if shot_count == 6 else None
    expected_video = "wan22_six_shot_final.mp4" if shot_count == 6 else None
    video_path = video_dir / expected_video if expected_video else None
    video_bytes = video_path.stat().st_size if video_path and video_path.is_file() else 0
    successful_shots = sorted({
        item.get("shot") for item in (receipt or {}).get("shots", [])
        if isinstance(item, dict)
        and isinstance(item.get("shot"), int)
        and item.get("status") == "SUCCESS"
    })
    required_shots = list(range(1, shot_count + 1)) if shot_count else []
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

    probe_details = None
    if video_path and video_bytes >= 100_000 and shot_count:
        probe_details, probe_error = inspect_mp4(video_path)
        if probe_error:
            reasons.append(probe_error)
    if receipt and video_bytes and receipt.get("output_bytes") is not None:
        if receipt.get("output_bytes") != video_bytes:
            reasons.append(
                f"receipt output_bytes {receipt.get('output_bytes')} does not match downloaded MP4 size {video_bytes}"
            )

    verified = bool(
        state == "COMPLETE"
        and receipt
        and receipt.get("status") == expected_status
        and required_shots
        and all(number in successful_shots for number in required_shots)
        and receipt.get("output") == expected_video
        and video_bytes >= 100_000
        and probe_details
        and not reasons
    )
    return {
        "schema": "kaggle-observer-artifact-status-v2",
        "scheduler_state": state,
        "kernel_failure": kernel_failure,
        "kernel_finished_utc": kernel_finished_utc,
        "kernel_log_age_seconds": kernel_log_age_seconds,
        "stale_kernel_log": stale_kernel_log,
        "execution_verified": verified,
        "production_execution_verified": verified,
        "shot_count": shot_count,
        "receipt_path": str(receipt_path),
        "receipt_status": receipt.get("status") if receipt else None,
        "successful_shots": successful_shots,
        "expected_video": expected_video,
        "video_path": str(video_path) if video_path else None,
        "video_bytes": video_bytes,
        "ffprobe": probe_details,
        "publication_approval": False,
        "reasons": [] if verified else reasons,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--video-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--kernel-log", type=Path)
    parser.add_argument("--observed-at")
    args = parser.parse_args()
    result = classify(args.state, args.receipt, args.video_dir, args.kernel_log, args.observed_at)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
