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


def scale_srt_timestamps(path: Path, tempo: float, video_duration: float) -> dict:
    """Scale Edge TTS sentence-boundary subtitles to match the tempo-adjusted narration."""
    content = path.read_text("utf-8-sig").replace("\r\n", "\n").strip()
    timestamp = re.compile(
        r"(?m)^(\d{2}:\d{2}:\d{2}),(\d{3}) --> "
        r"(\d{2}:\d{2}:\d{2}),(\d{3})$"
    )

    def to_seconds(clock: str, ms: str) -> float:
        hours, minutes, seconds = (int(part) for part in clock.split(":"))
        return hours * 3600 + minutes * 60 + seconds + int(ms) / 1000

    def to_stamp(value: float) -> str:
        value = max(0.0, min(video_duration, value))
        total_ms = int(round(value * 1000))
        hours, remainder = divmod(total_ms, 3_600_000)
        minutes, remainder = divmod(remainder, 60_000)
        seconds, millis = divmod(remainder, 1000)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"

    matches = list(timestamp.finditer(content))
    if not matches:
        raise RuntimeError("Edge TTS did not produce valid SRT timestamps.")
    for match in reversed(matches):
        start = to_seconds(match.group(1), match.group(2)) / tempo
        end = to_seconds(match.group(3), match.group(4)) / tempo
        if end <= start:
            raise RuntimeError("Invalid or zero-length subtitle cue.")
        replacement = f"{to_stamp(start)} --> {to_stamp(end)}"
        content = content[:match.start()] + replacement + content[match.end():]
    path.write_text(content + "\n", encoding="utf-8")
    if content.count("-->") != len(matches):
        raise RuntimeError("Subtitle timestamp validation failed.")
    last_end = to_seconds(matches[-1].group(3), matches[-1].group(4)) / tempo
    if last_end > video_duration + 0.25:
        raise RuntimeError(
            f"Subtitle timing exceeds final video: {last_end:.2f}s > {video_duration:.2f}s"
        )
    cue_intervals = []
    for match in matches:
        start = to_seconds(match.group(1), match.group(2)) / tempo
        end = to_seconds(match.group(3), match.group(4)) / tempo
        cue_intervals.append((round(start, 3), round(min(end, video_duration), 3)))
    return {
        "cue_count": len(matches),
        "last_cue_end_seconds": round(last_end, 3),
        "cue_intervals": cue_intervals,
    }


def make_story_beat_filters(cue_intervals: list[tuple[float, float]]) -> str:
    """Add concise chapter labels timed to the narration's sentence cues."""
    labels = [
        "01  FIND THE TASK",
        "02  CONNECT THE TOOLS",
        "03  VERIFY THE WORK",
        "04  SELL THE OUTCOME",
        "05  PROVE  THEN SCALE",
    ]
    if len(cue_intervals) != len(labels):
        raise RuntimeError(
            f"Expected {len(labels)} narration cues for story labels; got {len(cue_intervals)}"
        )
    filters = []
    for label, (start, end) in zip(labels, cue_intervals):
        filters.append(
            "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
            f"text='{label}':fontcolor=white:fontsize=15:"
            "box=1:boxcolor=black@0.48:boxborderw=9:"
            "x=22:y=54:"
            f"enable='between(t,{start:.3f},{end:.3f})'"
        )
    return ",".join(filters)

def make_prompt(shot: int) -> str:
    common = (
        "Continue the exact same cinematic short from the supplied final frame. Preserve the same clearly adult male founder, "
        "same face, short swept dark hair, subtle stubble, tailored dark navy three-piece suit, crisp white shirt and black tie, "
        "same body proportions and premium cinematic anime-realism style. Do not redesign him or change wardrobe. "
        "Keep the same warm technology-library "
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
    """Assemble video-only shots, add full-length narration, and hard-fail weak audio."""
    silent_dir = OUT / "video_only"
    silent_dir.mkdir(exist_ok=True)
    concat = OUT / "concat_video_only.txt"
    entries = []
    for idx in range(1, 7):
        source = SHOTS / f"shot_{idx}.mp4"
        if not source.is_file():
            raise RuntimeError(f"Missing shot required for assembly: {source}")
        silent_clip = silent_dir / f"shot_{idx}.mp4"
        run([
            "ffmpeg", "-y", "-i", str(source), "-map", "0:v:0", "-an",
            "-vf", "scale=480:854:force_original_aspect_ratio=increase,crop=480:854,setsar=1,format=yuv420p",
            "-r", "24", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-movflags", "+faststart", str(silent_clip),
        ])
        entries.append(f"file '{silent_clip.resolve()}'")
    concat.write_text("\n".join(entries) + "\n", encoding="utf-8")

    silent_final = OUT / "video_only_final.mp4"
    run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
        "-an", "-c:v", "copy", "-movflags", "+faststart", str(silent_final),
    ])
    video_probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,width,height,r_frame_rate",
        "-of", "json", str(silent_final)
    ], text=True))
    video = next((x for x in video_probe["streams"] if x.get("codec_type") == "video"), None)
    if not video or (video.get("width"), video.get("height")) != (480, 854):
        raise RuntimeError(f"Video-only assembly failed resolution/stream validation: {video_probe}")
    duration = float(video_probe["format"]["duration"])
    if not 20 <= duration <= 35:
        raise RuntimeError(f"Unexpected assembled video duration: {duration:.3f}s")

    narration_text = (
        "AI agents can automate repetitive business work. "
        "Pick one costly task, connect the right tools, set clear permissions, "
        "and verify every result. Offer faster research, customer support, "
        "or smoother operations. Businesses pay for useful outcomes, not AI hype. "
        "Prove the value with real results, then scale the service."
    )
    narration = OUT / "narration.mp3"
    subtitles = OUT / "narration.srt"
    tts = subprocess.run([
        "edge-tts", "--voice", "en-US-GuyNeural", "--rate", "-5%",
        "--text", narration_text, "--write-media", str(narration),
        "--write-subtitles", str(subtitles),
    ], text=True, capture_output=True, check=False, timeout=180)
    if (
        tts.returncode != 0
        or not narration.is_file()
        or narration.stat().st_size < 10000
        or not subtitles.is_file()
        or subtitles.stat().st_size < 100
    ):
        raise RuntimeError(
            f"Free Edge TTS narration/subtitle generation failed: {tts.stderr[-2000:]}"
        )
    narration_probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "json", str(narration)
    ], text=True))
    narration_duration = float(narration_probe["format"]["duration"])
    tempo = narration_duration / duration
    if not 0.85 <= tempo <= 1.15:
        raise RuntimeError(
            f"Narration duration mismatch: voice={narration_duration:.2f}s, "
            f"video={duration:.2f}s; refusing excessive speed change."
        )

    subtitle_qc = scale_srt_timestamps(subtitles, tempo, duration)
    final = OUT / "zerogpu_anonymous_six_shot_final.mp4"
    subtitle_filter = (
        "subtitles=filename='output/narration.srt':"
        "force_style='FontName=DejaVu Sans,FontSize=11,Bold=1,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=1.5,Shadow=0,Alignment=2,MarginV=48'"
    )
    story_beats = make_story_beat_filters(subtitle_qc["cue_intervals"])
    run([
        "ffmpeg", "-y", "-i", str(silent_final), "-i", str(narration),
        "-filter_complex",
        f"[0:v]{subtitle_filter},{story_beats}[v];"
        f"[1:a]atempo={tempo:.6f},loudnorm=I=-16:TP=-1.5:LRA=11[a]",
        "-map", "[v]", "-map", "[a]", "-t", f"{duration:.6f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        "-ar", "44100", "-ac", "2", "-movflags", "+faststart", str(final),
    ])

    final_probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_type,codec_name,width,height,sample_rate",
        "-of", "json", str(final)
    ], text=True))
    final_video = next((x for x in final_probe["streams"] if x.get("codec_type") == "video"), None)
    final_audio = next((x for x in final_probe["streams"] if x.get("codec_type") == "audio"), None)
    final_duration = float(final_probe["format"]["duration"])
    if not final_video or not final_audio:
        raise RuntimeError(f"Final MP4 must contain both video and narration audio: {final_probe}")
    if (final_video.get("width"), final_video.get("height")) != (480, 854):
        raise RuntimeError(f"Final video dimensions are wrong: {final_video}")
    if abs(final_duration - duration) > 0.35:
        raise RuntimeError(f"Audio/video duration mismatch: video={duration:.3f}s final={final_duration:.3f}s")

    audio_check = subprocess.run([
        "ffmpeg", "-hide_banner", "-i", str(final),
        "-vn", "-af", "volumedetect,silencedetect=noise=-50dB:d=1.5",
        "-f", "null", "-",
    ], text=True, capture_output=True, check=False, timeout=180)
    if audio_check.returncode != 0:
        raise RuntimeError(f"Audio QC command failed: {audio_check.stderr[-2000:]}")
    mean_match = re.search(r"mean_volume:\s*(-?inf|-?[0-9.]+) dB", audio_check.stderr)
    peak_match = re.search(r"max_volume:\s*(-?inf|-?[0-9.]+) dB", audio_check.stderr)
    if not mean_match or not peak_match:
        raise RuntimeError("Audio QC could not read mean/peak volume.")
    mean_db = float("-inf") if mean_match.group(1) == "-inf" else float(mean_match.group(1))
    peak_db = float("-inf") if peak_match.group(1) == "-inf" else float(peak_match.group(1))
    silence_starts = re.findall(r"silence_start:\s*([0-9.]+)", audio_check.stderr)
    silence_ends = re.findall(r"silence_end:\s*([0-9.]+)", audio_check.stderr)
    if mean_db < -35 or peak_db < -18:
        raise RuntimeError(f"Audio level QC failed: mean={mean_db}dB peak={peak_db}dB")
    if silence_starts or silence_ends:
        raise RuntimeError(
            "Audio contains a silence interval of at least 1.5 seconds; "
            f"starts={silence_starts}, ends={silence_ends}"
        )

    decode = subprocess.run([
        "ffmpeg", "-v", "error", "-i", str(final), "-f", "null", "-"
    ], text=True, capture_output=True, check=False, timeout=300)
    if decode.returncode != 0:
        raise RuntimeError(f"Final MP4 full decode failed: {decode.stderr[-3000:]}")

    for stale_key in (
        "blocked_at_shot", "retry_after_utc", "reason", "last_error",
        "retry_policy", "updated_at_utc",
    ):
        report.pop(stale_key, None)
    report.update({
        "status": "COMPLETE",
        "technical_status": "COMPLETE",
        "publication_status": "NOT_APPROVED",
        "publication_gate": {
            "ready": False,
            "blockers": [
                "Founder identity and reference wardrobe are not consistently preserved across all six existing shots.",
                "Narration has technical loudness and silence checks but has not received a human listening review.",
                "Final editorial review and approval have not been recorded.",
            ],
            "note": (
                "Technical completion means the MP4 assembled and passed automated checks. "
                "It does not mean the video is approved for publication."
            ),
        },
        "provider": "Hugging Face ZeroGPU anonymous public pool",
        "space": SPACE,
        "model_for_new_shots": "LTX-2.5",
        "authentication": "none",
        "shots_generated": 6,
        "final_video": str(final),
        "final_video_bytes": int(final_probe["format"]["size"]),
        "final_duration_seconds": final_duration,
        "final_dimensions": "480x854",
        "final_fps": "24",
        "audio": {
            "source": "Edge TTS en-US-GuyNeural",
            "narration_file": str(narration),
            "narration_text": narration_text,
            "duration_seconds": narration_duration,
            "tempo_factor": round(tempo, 6),
            "codec": final_audio.get("codec_name"),
            "mean_volume_db": mean_db,
            "peak_volume_db": peak_db,
            "silence_gate": "PASS: no silence interval >=1.5 seconds",
            "full_decode": True,
            "subtitles": {
                "source": "Edge TTS sentence-boundary SRT",
                "burned_into_video": True,
                "sidecar_file": str(subtitles),
                **subtitle_qc,
                "visual_story_beats": [
                    "FIND THE TASK",
                    "CONNECT THE TOOLS",
                    "VERIFY THE WORK",
                    "SELL THE OUTCOME",
                    "PROVE THEN SCALE",
                ],
                "story_beats_burned_in": True,
            },
        },
        "completed_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "note": "Shots 1-4 preserved from checkpoint; shots 5-6 generated anonymously on public LTX-2.5 ZeroGPU, each conditioned on the previous shot's final frame. Final audio is newly generated narration, not model-clip audio.",
    })
    (OUT / "production_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (OUT / "zerogpu_anonymous_six_shot_receipt.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("Six-shot MP4 assembled, narrated, fully decoded and audio-QC validated:", json.dumps(report, indent=2), flush=True)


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
    raise RuntimeError(
        "LEGACY_AUDIO_PATH_DISABLED: this workflow previously generated narration with Edge TTS. "
        "It is blocked until a user-selected Kokoro narration artifact is wired in. "
        "No Edge TTS fallback and no ZeroGPU shot generation are permitted from this legacy entry point."
    )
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
            print("Six-shot output already exists; refreshing validated receipt without a GPU request.", flush=True)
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
