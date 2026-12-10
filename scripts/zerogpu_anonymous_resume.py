#!/usr/bin/env python3
"""Resume shots 5-6 anonymously on the public LTX-2.5 ZeroGPU Space.

No HF token is read or sent. One inference request is made per invocation.
Completed shots 1-4 are restored from the preserved checkpoint artifact.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
import zipfile
from pathlib import Path

import requests

REPO = os.environ["GITHUB_REPOSITORY"]
GH_TOKEN = os.environ["GH_TOKEN"]
RUN_ID = str(os.environ.get("GITHUB_RUN_ID", ""))
TOPIC = "Earn using AI agents in 2027"
WORKFLOW_FILE = "zerogpu-anonymous-six-shot.yml"
ARTIFACT_NAME = "zerogpu-anonymous-six-shot"
BOOTSTRAP_ARTIFACT_ID = 15480863317
SPACE = "Lightricks/LTX-2.5"
BASE_API = f"https://api.github.com/repos/{REPO}"
HEADERS = {
    "Authorization": f"Bearer {GH_TOKEN}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}
OUT = Path("output")
SHOTS = OUT / "shots"
OUT.mkdir(exist_ok=True)
SHOTS.mkdir(exist_ok=True)


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def normalize_topic(value: str) -> str:
    value = (value or "").replace("\\n", " ").replace("\n", " ")
    return " ".join(value.split()).strip()


def github_json(url: str) -> dict:
    response = requests.get(url, headers=HEADERS, timeout=60)
    response.raise_for_status()
    return response.json()


def find_latest_checkpoint_artifact() -> int | None:
    url = f"{BASE_API}/actions/workflows/{WORKFLOW_FILE}/runs?per_page=30"
    runs = github_json(url).get("workflow_runs", [])
    for workflow_run in sorted(runs, key=lambda x: x.get("created_at", ""), reverse=True):
        if str(workflow_run.get("id")) == RUN_ID or workflow_run.get("status") != "completed":
            continue
        artifacts = github_json(
            f"{BASE_API}/actions/runs/{workflow_run['id']}/artifacts?per_page=100"
        ).get("artifacts", [])
        for artifact in artifacts:
            if artifact.get("name") == ARTIFACT_NAME and not artifact.get("expired"):
                return int(artifact["id"])
    return None


def download_artifact(artifact_id: int) -> zipfile.ZipFile:
    response = requests.get(
        f"{BASE_API}/actions/artifacts/{artifact_id}/zip",
        headers=HEADERS,
        timeout=180,
    )
    response.raise_for_status()
    return zipfile.ZipFile(io.BytesIO(response.content))


def member_ending(archive: zipfile.ZipFile, suffix: str) -> str | None:
    matches = [name for name in archive.namelist() if name.endswith(suffix)]
    if len(matches) > 1:
        raise RuntimeError(f"Ambiguous checkpoint member for {suffix}: {matches}")
    return matches[0] if matches else None


def restore_checkpoint() -> tuple[int, dict]:
    artifact_id = find_latest_checkpoint_artifact()
    source = "latest anonymous ZeroGPU checkpoint"
    if artifact_id is None:
        artifact_id = BOOTSTRAP_ARTIFACT_ID
        source = "preserved four-shot checkpoint"
    print(f"Restoring {source}; artifact_id={artifact_id}", flush=True)
    archive = download_artifact(artifact_id)

    for idx in range(1, 7):
        for suffix in (f"shots/shot_{idx}.mp4", f"shots/shot_{idx}_last_frame.png"):
            member = member_ending(archive, suffix)
            if member:
                target = SHOTS / Path(suffix).name
                target.write_bytes(archive.read(member))

    for filename in ("topic.txt", "script_plan.json", "production_report.json"):
        member = member_ending(archive, filename)
        if member:
            (OUT / filename).write_bytes(archive.read(member))

    saved_topic = normalize_topic((OUT / "topic.txt").read_text("utf-8")) if (OUT / "topic.txt").exists() else TOPIC
    if saved_topic.casefold() != TOPIC.casefold():
        raise RuntimeError(f"Checkpoint topic mismatch: expected {TOPIC!r}, got {saved_topic!r}")

    count = 0
    for idx in range(1, 7):
        video = SHOTS / f"shot_{idx}.mp4"
        frame = SHOTS / f"shot_{idx}_last_frame.png"
        if video.is_file() and frame.is_file() and video.stat().st_size > 50000 and frame.stat().st_size > 1000:
            count = idx
        else:
            break
    if count < 4:
        raise RuntimeError(f"Refusing to replace or skip preserved work: only {count}/4 required source shots restored")
    print(f"Verified contiguous checkpoint: {count}/6 shots", flush=True)
    return count, {"artifact_id": artifact_id, "source": source}


def probe_video(path: Path) -> dict:
    raw = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_type,codec_name,width,height",
        "-of", "json", str(path)
    ], text=True)
    data = json.loads(raw)
    video = next((stream for stream in data["streams"] if stream.get("codec_type") == "video"), None)
    if not video:
        raise RuntimeError(f"No video stream in {path}")
    duration = float(data["format"]["duration"])
    if duration < 2.0 or duration > 10.0:
        raise RuntimeError(f"Unexpected clip duration {duration}s in {path}")
    return {"duration_seconds": duration, "bytes": int(data["format"]["size"]), **video}


def make_prompt(shot: int) -> str:
    common = (
        "Continue the exact same cinematic short from the supplied final frame. Preserve the same clearly adult male founder, "
        "same face, short swept dark hair, subtle stubble, charcoal blazer and black crew-neck shirt, same body proportions "
        "and premium cinematic anime-realism style. Do not redesign him or change wardrobe. Keep the same warm technology-library "
        "environment, coherent lighting and natural anatomy. One continuous shot, smooth restrained camera movement, "
        "visible human motion and expressive eyes, realistic hand movement, no cuts, no frozen pose. "
    )
    if shot == 5:
        action = (
            "He turns from the wall of research screens toward a large wooden desk, walks two natural steps, and opens a neatly "
            "organized report. As he studies it, a small luminous idea-orb forms above the page and connects to several "
            "holographic workflow nodes around him. He follows the connections with his eyes and gives a thoughtful nod. "
            "Books and papers remain physical objects in the library; holograms are subtle and integrated, not floating text."
        )
    else:
        action = (
            "He closes the report, turns naturally toward the camera, and gives a restrained confident smile with a clear "
            "thumbs-up. Behind him, abstract calendar-like panels flip forward and settle into a bright new-year visual, "
            "but contain no readable letters, numbers or dates. The connected AI-agent workflow glows steadily in the background. "
            "Finish on a composed hero frame with a gentle camera pullback and natural breathing."
        )
    return common + action + (
        " No readable text, letters, numbers, logos, captions, subtitles or watermarks. "
        "No face morphing, identity drift, extra fingers, duplicate limbs, jitter, flicker or abrupt transitions."
    )


def generate_one_shot(shot: int, report: dict) -> None:
    # Force an unauthenticated request. Do not spoof or forward visitor identity tokens.
    os.environ.pop("HF_TOKEN", None)
    os.environ.pop("HUGGING_FACE_HUB_TOKEN", None)
    os.environ.pop("HUGGINGFACEHUB_API_TOKEN", None)
    from gradio_client import Client, handle_file

    input_frame = SHOTS / f"shot_{shot - 1}_last_frame.png"
    if not input_frame.is_file():
        raise RuntimeError(f"Missing continuity frame: {input_frame}")

    print(f"Connecting to public Space {SPACE} without authentication", flush=True)
    client = Client(SPACE, token=None, httpx_kwargs={"timeout": 1500}, verbose=True)
    api = client.view_api(return_format="dict")
    endpoint = api.get("named_endpoints", {}).get("/run")
    if not endpoint:
        raise RuntimeError("Public LTX-2.5 Space no longer exposes the verified /run endpoint")
    params = endpoint.get("parameters", [])
    if len(params) != 10:
        raise RuntimeError(f"LTX-2.5 /run API schema changed: expected 10 inputs, found {len(params)}")
    print("Verified public /run schema (10 inputs); submitting one clip only", flush=True)

    prompt = make_prompt(shot)
    seed = 20261210 + shot
    duration_seconds = 3.0
    frames = int(round(duration_seconds * 24)) // 8 * 8 + 1
    # Mirror the live Lightricks Space's _duration formula and xlarge 2x quota multiplier.
    requested_gpu_seconds = int(min(400, max(60, 30 + (896 * 512 * frames) / 1_500_000 + 8)))
    quota_reservation_seconds = requested_gpu_seconds * 2
    if quota_reservation_seconds > 120:
        raise RuntimeError(f"Anonymous quota preflight: request would reserve {quota_reservation_seconds}s; unauthenticated daily allowance is 120s")
    print(f"Anonymous ZeroGPU reservation preflight: {quota_reservation_seconds}s for {duration_seconds}s output", flush=True)
    report["expected_quota_reservation_seconds"] = quota_reservation_seconds
    report["requested_clip_seconds"] = duration_seconds
    attempted_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    report["last_attempt_at_utc"] = attempted_at
    report["last_attempted_shot"] = shot
    (OUT / "production_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    started = time.time()
    job = client.submit(
        prompt,
        handle_file(str(input_frame)),
        896,
        512,
        duration_seconds,
        seed,
        "conv",
        False,
        False,
        False,
        api_name="/run",
    )
    result = job.result()
    elapsed = round(time.time() - started, 2)
    value = result[0] if isinstance(result, (tuple, list)) else result
    if isinstance(value, dict):
        value = value.get("path") or value.get("url")
    if not value:
        raise RuntimeError(f"LTX-2.5 returned no video: {result!r}")

    raw_path = SHOTS / f"shot_{shot}_raw.mp4"
    if str(value).startswith(("http://", "https://")):
        response = requests.get(str(value), timeout=180)
        response.raise_for_status()
        raw_path.write_bytes(response.content)
    else:
        source = Path(str(value))
        if not source.is_file():
            raise RuntimeError(f"LTX-2.5 returned a missing local file: {value!r}")
        shutil.copy2(source, raw_path)

    output_path = SHOTS / f"shot_{shot}.mp4"
    run([
        "ffmpeg", "-y", "-i", str(raw_path),
        "-vf", "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,setsar=1,format=yuv420p",
        "-r", "24", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart", str(output_path),
    ])
    frame_path = SHOTS / f"shot_{shot}_last_frame.png"
    run([
        "ffmpeg", "-y", "-sseof", "-0.08", "-i", str(output_path),
        "-frames:v", "1", str(frame_path),
    ])
    if not frame_path.is_file() or frame_path.stat().st_size < 1000:
        raise RuntimeError(f"Shot {shot}: final continuity frame was not created")
    metadata = probe_video(output_path)
    report.setdefault("shot_records", []).append({
        "shot": shot,
        "provider": "Hugging Face ZeroGPU anonymous public pool",
        "space": SPACE,
        "model": "LTX-2.5",
        "authentication": "none",
        "input_frame": str(input_frame),
        "output": str(output_path),
        "continuity_frame": str(frame_path),
        "elapsed_seconds": elapsed,
        "seed": seed,
        **metadata,
    })
    report["shots_generated"] = shot
    report["status"] = "RUNNING" if shot < 6 else "SIX_SHOTS_GENERATED"
    report["last_successful_shot"] = shot
    report["last_success_at_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (OUT / "production_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Shot {shot}/6 generated and checkpointed: {metadata}", flush=True)


def assemble(report: dict) -> None:
    concat = OUT / "concat.txt"
    concat.write_text("".join(f"file '{(SHOTS / f'shot_{i}.mp4').resolve()}'\n" for i in range(1, 7)), encoding="utf-8")
    final = OUT / "zerogpu_anonymous_six_shot_final.mp4"
    run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
        "-vf", "scale=480:854:force_original_aspect_ratio=increase,crop=480:854,setsar=1,format=yuv420p",
        "-r", "24", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart", str(final),
    ])
    raw = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_type,width,height,r_frame_rate",
        "-of", "json", str(final)
    ], text=True)
    probe = json.loads(raw)
    video = next(s for s in probe["streams"] if s.get("codec_type") == "video")
    duration = float(probe["format"]["duration"])
    if (video.get("width"), video.get("height")) != (480, 854) or not 20 <= duration <= 35:
        raise RuntimeError(f"Final MP4 failed validation: {probe}")
    report.update({
        "status": "COMPLETE",
        "provider": "Hugging Face ZeroGPU anonymous public pool",
        "space": SPACE,
        "model_for_new_shots": "LTX-2.5",
        "authentication": "none",
        "shots_generated": 6,
        "final_video": str(final),
        "final_video_bytes": int(probe["format"]["size"]),
        "final_duration_seconds": duration,
        "final_dimensions": "480x854",
        "final_fps": "24",
        "completed_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "note": "Shots 1-4 were preserved from the existing checkpoint. Shots 5-6 were generated anonymously on the public LTX-2.5 ZeroGPU Space, each conditioned on the previous shot's final frame.",
    })
    (OUT / "production_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (OUT / "zerogpu_anonymous_six_shot_receipt.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("Six-shot MP4 assembled and validated:", json.dumps(report, indent=2), flush=True)


def mark_waiting_for_cooldown(report: dict, next_shot: int, now: datetime | None = None) -> dict:
    """Persist an honest resumable state when quota cooldown blocks the next shot."""
    now = now or datetime.now(timezone.utc)
    last_attempt = report.get("last_attempt_at_utc")
    retry_after = None
    if last_attempt:
        try:
            last_dt = datetime.fromisoformat(str(last_attempt).replace("Z", "+00:00"))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            retry_after = last_dt.astimezone(timezone.utc).timestamp() + 24 * 60 * 60
        except (TypeError, ValueError):
            retry_after = None
    if retry_after is None or retry_after <= now.timestamp():
        retry_after = now.timestamp() + 24 * 60 * 60
    report.update({
        "status": "WAITING_FOR_COOLDOWN",
        "blocked_at_shot": next_shot,
        "retry_after_utc": datetime.fromtimestamp(retry_after, timezone.utc).isoformat().replace("+00:00", "Z"),
        "updated_at_utc": now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "retry_policy": "Resume from the last verified contiguous shot after the anonymous 24-hour quota window; no duplicate request is submitted during cooldown.",
    })
    return report


def main() -> int:
    count, restore = restore_checkpoint()
    (OUT / "topic.txt").write_text(TOPIC + "\n", encoding="utf-8")
    report_path = OUT / "production_report.json"
    if report_path.is_file():
        try:
            report = json.loads(report_path.read_text("utf-8"))
        except Exception:
            report = {}
    else:
        report = {}
    report.update({
        "topic": TOPIC,
        "checkpoint_restore": restore,
        "provider": "Hugging Face ZeroGPU anonymous public pool",
        "space": SPACE,
        "model_for_new_shots": "LTX-2.5",
        "authentication": "none",
        "shots_preserved": 4,
    })

    if count == 6:
        final = OUT / "zerogpu_anonymous_six_shot_final.mp4"
        if final.is_file() and final.stat().st_size > 100000:
            report["status"] = "COMPLETE"
            print("Six-shot output already exists; no new GPU request submitted.", flush=True)
            return 0
        assemble(report)
        return 0

    last_attempt = report.get("last_attempt_at_utc")
    if last_attempt:
        try:
            last_dt = datetime.fromisoformat(str(last_attempt).replace("Z", "+00:00"))
            age = (datetime.now(timezone.utc) - last_dt).total_seconds()
            if age < 24 * 60 * 60:
                next_shot = count + 1
                mark_waiting_for_cooldown(report, next_shot)
                report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
                print(f"Anonymous ZeroGPU cooldown guard: last attempt was {age:.0f}s ago; shot {next_shot} remains queued until {report['retry_after_utc']}.", flush=True)
                print(json.dumps(report, indent=2), flush=True)
                return 0
        except Exception as exc:
            print(f"Ignoring unreadable last_attempt_at_utc value: {exc}", flush=True)

    shot = count + 1
    if shot not in (5, 6):
        raise RuntimeError(f"Expected to resume at shot 5 or 6, found next shot {shot}")
    try:
        generate_one_shot(shot, report)
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"
        report.update({
            "status": "WAITING_FOR_QUOTA" if re.search(r"quota|rate.?limit|too many requests|currently unavailable|queue.*full|no gpu", message, re.I) else "GENERATION_FAILED",
            "blocked_at_shot": shot,
            "last_error": message[:2000],
            "retry_policy": "Next daily scheduled run resumes from the last verified shot; no same-run duplicate request.",
            "updated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2), flush=True)
        if report["status"] == "WAITING_FOR_QUOTA":
            return 0
        raise

    if shot == 6:
        assemble(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
