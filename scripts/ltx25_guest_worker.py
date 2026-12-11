"""
LTX-2.5 anonymous tier-0 worker.

Tier 0 only. Swapping in main() plus source.py enables
source failover.

When swapping in the rotating main(), carry the
configure() call and the token guard across — that
version predates them.
"""

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

# Uncomment this import when swapping main() and adding source.py:
# from source import Source, make_sources, probe_ipv6, restore_ipv6


SPACE_ID = "Lightricks/LTX-2.5"
API_NAME = "/run"
TIMEOUT = httpx.Timeout(300.0, connect=15.0)
POLL_SECONDS = 5
JOB_TIMEOUT_SECONDS = 1800
OUTPUT_DIR = Path("generated_videos")
HEIGHT = 896
WIDTH = 512
DURATION_S = 2.0
DECODER = "conv"
AUTO_LEN = False
RANDOMIZE_SEED = True
ENHANCE_PROMPT = True


def configure_anonymous_huggingface_home() -> Path:
    """Isolate Hugging Face token lookup from the user's normal cache."""
    home = Path(tempfile.mkdtemp(prefix="ltx-anon-hf-"))
    os.environ["HF_HOME"] = str(home)
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"

    import huggingface_hub.constants as hfc

    hfc.HF_HOME = str(home)
    hfc.HF_TOKEN_PATH = str(home / "token")
    return home


def precomputed_reservation_seconds() -> int:
    """Estimate reservation from configured dimensions and duration."""
    frames = max(25, round(DURATION_S * 24) // 8 * 8 + 1)
    return int(
        2 * min(
            400,
            max(60, 30 + HEIGHT * WIDTH * frames / 1_500_000 + 8),
        )
    )


def positional_arguments(prompt) -> tuple:
    """Return the ten /run inputs in the LTX-2.5 API order."""
    # prompt, image, height, width, duration, seed, decoder,
    # auto_len, randomize_seed, enhance_prompt.
    return (
        prompt,
        None,
        HEIGHT,
        WIDTH,
        DURATION_S,
        42,
        DECODER,
        AUTO_LEN,
        RANDOMIZE_SEED,
        ENHANCE_PROMPT,
    )


def extract_video_path(obj) -> Path:
    """Extract the generated video path from a Gradio result."""
    value = None

    if isinstance(obj, (str, Path)):
        value = obj
    elif isinstance(obj, dict):
        value = obj.get("path") or obj.get("url")
    else:
        value = getattr(obj, "path", None)

    if not value:
        raise RuntimeError(f"Could not extract video path from result: {obj!r}")

    return Path(value)


def ffprobe_streams(path) -> set[str]:
    """Return media stream types reported by ffprobe."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "stream=codec_type",
            "-of", "csv=p=0",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return {
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip()
    }


def timestamp() -> str:
    """Return a UTC timestamp suitable for output filenames."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


async def call_in_thread(fn, *args, **kwargs):
    """Run a blocking function in a worker thread."""
    return await asyncio.to_thread(fn, *args, **kwargs)


async def main():
    parser = argparse.ArgumentParser(
        description="Generate LTX-2.5 videos using the anonymous tier-0 path."
    )
    parser.add_argument("prompt", nargs="?", help="A single generation prompt.")
    parser.add_argument(
        "--prompts-file",
        type=Path,
        help="UTF-8 text file containing one prompt per line.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate configuration and token isolation without submitting.",
    )
    args = parser.parse_args()

    prompts = []

    if args.prompt:
        prompts.append(args.prompt.strip())

    if args.prompts_file:
        if not args.prompts_file.is_file():
            parser.error(f"Prompts file does not exist: {args.prompts_file}")

        prompts.extend(
            line.strip()
            for line in args.prompts_file.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )

    if not prompts and not args.dry_run:
        parser.error("Provide a prompt or --prompts-file.")

    reservation_seconds = precomputed_reservation_seconds()
    assert reservation_seconds == 120, (
        f"Unexpected reservation estimate: {reservation_seconds}"
    )

    configure_anonymous_huggingface_home()

    import huggingface_hub

    token = huggingface_hub.get_token()

    print(f"Space: {SPACE_ID}")
    print(f"API: {API_NAME}")
    print(f"Resolution: {WIDTH}x{HEIGHT}")
    print(f"Duration: {DURATION_S}s")
    print(f"Reservation: {reservation_seconds}s")
    print(f"Prompts: {len(prompts)}")
    print(f"Token: {token}")

    if token is not None:
        raise RuntimeError(
            "Hugging Face token isolation failed. "
            "Refusing to run because this would not be anonymous."
        )

    if args.dry_run:
        if prompts:
            print("First request arguments:")
            print(repr(positional_arguments(prompts[0])))
        else:
            print("Dry run: no prompt supplied; no request will be submitted.")
        return 0

    from gradio_client import Client

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    def create_client():
        return Client(
            SPACE_ID,
            token=None,
            verbose=False,
        )

    client = await call_in_thread(create_client)

    completed = 0

    for index, prompt in enumerate(prompts, start=1):
        print(f"[{index}/{len(prompts)}] Submitting generation request.")

        try:
            try:
                job = await call_in_thread(
                    client.submit,
                    *positional_arguments(prompt),
                    api_name=API_NAME,
                )
            except Exception as submit_exc:
                if not re.search(
                    r"Expired ZeroGPU proxy token",
                    str(submit_exc),
                    re.I,
                ):
                    raise

                print(
                    "Expired ZeroGPU proxy token detected. "
                    "Rebuilding client once and retrying submission."
                )
                client = await call_in_thread(create_client)

                job = await call_in_thread(
                    client.submit,
                    *positional_arguments(prompt),
                    api_name=API_NAME,
                )

            started = time.monotonic()

            while not await call_in_thread(job.done):
                elapsed = time.monotonic() - started

                if elapsed > JOB_TIMEOUT_SECONDS:
                    raise TimeoutError(
                        f"Generation exceeded {JOB_TIMEOUT_SECONDS} seconds."
                    )

                await asyncio.sleep(POLL_SECONDS)

            result = await call_in_thread(job.result)

            if not isinstance(result, (tuple, list)) or not result:
                raise RuntimeError(
                    f"Unexpected LTX-2.5 result structure: {result!r}"
                )

            video_path = extract_video_path(result[0])

            if not video_path.is_file():
                raise FileNotFoundError(
                    f"Generated video file does not exist: {video_path}"
                )

            streams = await call_in_thread(ffprobe_streams, video_path)
            missing = {"video", "audio"} - streams
            if missing:
                raise RuntimeError(
                    f"Output lacks {sorted(missing)}: {video_path}"
                )

            safe_prompt = re.sub(
                r"[^a-zA-Z0-9_-]+",
                "_",
                prompt[:48],
            ).strip("_") or "prompt"

            output_path = OUTPUT_DIR / (
                f"{timestamp()}_{index:02d}_{safe_prompt}.mp4"
            )

            shutil.copy2(video_path, output_path)

            metadata = {
                "space_id": SPACE_ID,
                "api_name": API_NAME,
                "prompt": prompt,
                "height": HEIGHT,
                "width": WIDTH,
                "duration_s": DURATION_S,
                "decoder": DECODER,
                "auto_len": AUTO_LEN,
                "randomize_seed": RANDOMIZE_SEED,
                "enhance_prompt": ENHANCE_PROMPT,
                "streams": sorted(streams),
                "output": str(output_path),
            }

            if len(result) >= 4:
                metadata.update({
                    "prompt_used": result[1],
                    "seed_returned_by_space": result[2],
                    "length_returned_by_space": result[3],
                })

            sidecar = output_path.with_suffix(".json")
            sidecar.write_text(
                json.dumps(metadata, indent=2, default=str),
                encoding="utf-8",
            )

            completed += 1
            print(f"Saved: {output_path}")
            print(f"Streams: {', '.join(sorted(streams))}")

        except Exception as exc:
            if re.search(r"exceeded|quota", str(exc), re.I):
                print(f"Quota rejection. Stopping without retry: {exc}")
                return 2

            print(f"Generation failed. Stopping: {type(exc).__name__}: {exc}")
            return 1

    print(f"Completed: {completed}/{len(prompts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
