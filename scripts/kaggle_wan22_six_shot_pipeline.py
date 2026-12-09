import os, sys, json, time, base64, shutil, subprocess, urllib.parse, traceback, hashlib, re
from pathlib import Path
from datetime import datetime, timezone

from wan22_runtime import mount_model_cache, PhaseBudget, notify, restore_checkpoint_dataset, publish_checkpoint_dataset

OUT = Path(os.environ.get("WAN22_OUTPUT_DIR", "/kaggle/working" if Path("/kaggle/working").exists() else "/content/wan22_working")).expanduser()
OUT.mkdir(parents=True, exist_ok=True)
REPORT = OUT / "wan22_six_shot_receipt.json"
IMAGE_B64 = "__CHARACTER_IMAGE_BASE64__"
WIDTH, HEIGHT, FPS = 480, 832, 8
FRAMES, STEPS = 33, 8
SHOT_LIMIT = int(os.environ.get("WAN22_SHOT_LIMIT", "6"))
if SHOT_LIMIT not in (2, 6):
    raise RuntimeError("WAN22_SHOT_LIMIT must be 2 for continuity validation or 6 for production.")
GENERATION_ALERT_SECONDS = int(os.environ.get("WAN22_GENERATION_ALERT_SECONDS", "3600"))
STALL_ALERT_SECONDS = int(os.environ.get("WAN22_STALL_ALERT_SECONDS", "600"))
INIT_TIMEOUT_SECONDS = int(os.environ.get("WAN22_INIT_TIMEOUT_SECONDS", "600"))

SHOTS = [
    {
        "id": 1,
        "action": "The founder stands at the central holographic workstation, studies a quiet blue interface, then deliberately raises his right hand toward one floating control panel. Begin the movement gently; end with his hand poised just before touching the panel.",
        "camera": "medium-wide establishing shot, slow controlled push-in",
    },
    {
        "id": 2,
        "action": "Continue from the exact hand position and body pose in the supplied start frame. His right index finger touches the panel; three distinct AI-agent panels unfold outward in sequence, connected by fine blue light paths. Keep his movement physically continuous.",
        "camera": "medium shot, subtle lateral camera drift, no cut",
    },
    {
        "id": 3,
        "action": "Continue the same action. The founder turns his eyes and shoulders slightly toward the research agent panel while keeping his right hand near the controls. A stream of organized research cards and source connections assembles holographically, with no readable text.",
        "camera": "over-shoulder medium shot, slow controlled pan",
    },
    {
        "id": 4,
        "action": "Continue from the previous pose. The founder moves his right hand smoothly toward the content-production panel. Abstract visual assets assemble into a polished video preview; he gives a small deliberate confirmation gesture.",
        "camera": "medium close-up with the holographic preview visible, gentle push-in",
    },
    {
        "id": 5,
        "action": "Continue the same gesture and position. The founder turns slightly toward the customer-automation panel. Several task indicators complete in sequence while he calmly supervises the agents; no exaggerated celebration.",
        "camera": "three-quarter medium shot, subtle arc movement",
    },
    {
        "id": 6,
        "action": "Continue from the previous shot's final pose. The founder lowers his right hand naturally as the connected agent panels settle into one coherent completed workflow. He looks toward the finished holographic system with quiet confidence.",
        "camera": "medium-wide closing shot, slow camera pull-back, preserve the same lab layout",
    },
]

receipt = {
    "status": "BOOTSTRAP",
    "started_utc": datetime.now(timezone.utc).isoformat(),
    "model": "Wan 2.2 TI2V 5B FP16 via ComfyUI",
    "task": "six-shot sequential image-to-video",
    "resolution": f"{WIDTH}x{HEIGHT}",
    "fps": FPS,
    "frames_per_shot": FRAMES,
    "steps": STEPS,
    "shot_count": SHOT_LIMIT,
    "identity_reference": "Founder Base Character image, reused for all six shots",
    "continuity": "previous shot exact final frame -> next shot start_image; founder image -> ref_pad_image",
    "watchdog_policy": "notification-only; never cancels or terminates generation",
    "shots": [],
}
def save():
    REPORT.write_text(json.dumps(receipt, indent=2))

def phase(name, **details):
    receipt.update({"phase": name, "phase_utc": datetime.now(timezone.utc).isoformat(), **details})
    save()
    print("PHASE_CHECKPOINT=" + json.dumps({"phase": name, **details}, ensure_ascii=False), flush=True)

def run(cmd, **kwargs):
    print("+", " ".join(map(str, cmd[:10])), flush=True)
    subprocess.run(cmd, check=True, **kwargs)

def upload_image(base_url, path: Path, remote_name: str):
    import requests
    with path.open("rb") as handle:
        response = requests.post(
            base_url + "/upload/image",
            files={"image": (remote_name, handle, "image/png" if path.suffix.lower() == ".png" else "image/jpeg")},
            data={"type": "input", "overwrite": "true"},
            timeout=180,
        )
    response.raise_for_status()
    return response.json()["name"]

def find_video_meta(history):
    for node in history.get("outputs", {}).values():
        candidates = list(node.get("videos", [])) + list(node.get("images", []))
        for item in candidates:
            name = str(item.get("filename", "")).lower()
            if name.endswith((".mp4", ".webm", ".mov", ".mkv")):
                return item
    raise RuntimeError("ComfyUI completed without a recognised video output.")

def inspect_mp4(path: Path, expected_fps: int, duration_range: tuple[float, float]) -> dict:
    """Probe and fully decode an MP4; reject corrupt, wrong-size or wrong-rate outputs."""
    if not path.is_file() or path.stat().st_size < 100_000:
        raise RuntimeError(f"MP4 missing or smaller than 100000 bytes: {path}")
    probe_text = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries",
            "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
            "-of", "json", str(path),
        ],
        text=True, timeout=60,
    )
    probe = json.loads(probe_text)
    videos = [x for x in probe.get("streams", []) if x.get("codec_type") == "video"]
    if not videos:
        raise RuntimeError(f"MP4 contains no video stream: {path}")
    video = videos[0]
    duration = float(probe.get("format", {}).get("duration", 0))
    checks = {
        "h264": video.get("codec_name") == "h264",
        "portrait_480x832": video.get("width") == WIDTH and video.get("height") == HEIGHT,
        "expected_frame_rate": video.get("r_frame_rate") == f"{expected_fps}/1",
        "duration_in_range": duration_range[0] <= duration <= duration_range[1],
    }
    failed = [name for name, passed in checks.items() if not passed]
    if failed:
        raise RuntimeError(f"MP4 QC failed for {path.name}: {failed}; probe={probe}")
    decode = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "null", "-"],
        capture_output=True, text=True, timeout=600,
    )
    if decode.returncode != 0:
        raise RuntimeError(f"Full MP4 decode failed for {path.name}: {decode.stderr[-4000:]}")
    return {
        "valid": True,
        "path": path.name,
        "bytes": path.stat().st_size,
        "codec": video.get("codec_name"),
        "width": video.get("width"),
        "height": video.get("height"),
        "frame_rate": video.get("r_frame_rate"),
        "duration_seconds": duration,
        "full_decode": True,
        "checks": checks,
    }


def valid_mp4(path: Path):
    try:
        inspect_mp4(path, FPS, (3.5, 4.6))
        return True
    except Exception:
        return False

def make_workflow(founder_name, start_name, prompt, seed, prefix):
    negative = (
        "face morphing, different person, changed hairstyle, changed clothing, extra people, "
        "duplicate face, extra fingers, malformed hands, deformed anatomy, jitter, flicker, "
        "abrupt cuts, text, subtitles, watermark, logo, low detail, blurry, scene reset"
    )
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_ti2v_5B_fp16.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
        "4": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": 8}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": negative}},
        "7": {"class_type": "LoadImage", "inputs": {"image": founder_name}},
        "13": {"class_type": "LoadImage", "inputs": {"image": start_name}},
        "8": {
            "class_type": "WanImageToVideo",
            "inputs": {
                "positive": ["5", 0], "negative": ["6", 0], "vae": ["3", 0],
                "start_image": ["13", 0], "ref_pad_image": ["7", 0],
                "width": WIDTH, "height": HEIGHT, "length": FRAMES, "batch_size": 1,
            },
        },
        "9": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["4", 0], "positive": ["8", 0], "negative": ["8", 1], "latent_image": ["8", 2],
                "seed": seed, "control_after_generate": "fixed", "steps": STEPS, "cfg": 4.5,
                "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1,
            },
        },
        "10": {
            "class_type": "VAEDecodeTiled",
            "inputs": {"samples": ["9", 0], "vae": ["3", 0], "tile_size": 256, "overlap": 64, "temporal_size": 16, "temporal_overlap": 4},
        },
        "11": {"class_type": "CreateVideo", "inputs": {"images": ["10", 0], "fps": FPS}},
        "12": {"class_type": "SaveVideo", "inputs": {"video": ["11", 0], "filename_prefix": prefix, "format": "auto", "codec": "auto"}},
    }

def wait_for_prompt(base_url, prompt_id, proc, shot_number):
    import requests
    started = time.monotonic()
    budget = PhaseBudget(f"shot_{shot_number:02d}_generation", GENERATION_ALERT_SECONDS, receipt, save)
    last_signature = None
    last_progress = time.monotonic()
    stall_sent = False
    poll = 0
    while True:
        time.sleep(15)
        poll += 1
        if proc.poll() is not None:
            raise RuntimeError(f"ComfyUI process exited during shot {shot_number}: {proc.poll()}")
        try:
            response = requests.get(base_url + "/history/" + prompt_id, timeout=30)
            response.raise_for_status()
            data = response.json()
        except requests.RequestException as api_error:
            receipt["last_comfyui_api_error"] = repr(api_error)
            if poll % 8 == 0:
                print("COMFYUI_API_RETRY=" + repr(api_error), flush=True)
            continue
        try:
            q = requests.get(base_url + "/queue", timeout=10)
            q.raise_for_status()
            queue_data = q.json()
            queue_remaining = len(queue_data.get("queue_running", [])) + len(queue_data.get("queue_pending", []))
        except Exception:
            queue_remaining = None
        log_path = OUT / "comfyui.log"
        log_size = log_path.stat().st_size if log_path.exists() else 0
        try:
            gpu_line = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                text=True, timeout=10,
            ).strip().splitlines()[0]
            gpu_util = float(gpu_line.split(",")[0].strip())
        except Exception:
            gpu_line, gpu_util = "unavailable", None
        try:
            cpu_line = subprocess.check_output(["ps", "-p", str(proc.pid), "-o", "%cpu=", "--no-headers"], text=True, timeout=5).strip() or "0"
            cpu_util = float(cpu_line)
        except Exception:
            cpu_line, cpu_util = "unavailable", None
        active = data.get(prompt_id, {})
        status = active.get("status", {}) if isinstance(active, dict) else {}
        signature = json.dumps({
            "queue": queue_remaining, "log_size": log_size,
            "status": status.get("status_str"), "completed": status.get("completed"),
            "message_count": len(status.get("messages", [])) if isinstance(status.get("messages"), list) else None,
        }, sort_keys=True)
        if signature != last_signature:
            last_signature = signature
            last_progress = time.monotonic()
            if stall_sent:
                notify("GENERATION_ACTIVITY_RESUMED", {"shot": shot_number, "prompt_id": prompt_id, "gpu": gpu_line, "comfyui_cpu_percent": cpu_line})
                stall_sent = False
        elapsed = round(time.monotonic() - started)
        budget.checkpoint({"shot": shot_number, "poll": poll, "elapsed_seconds": elapsed, "queue_remaining": queue_remaining, "gpu": gpu_line, "log_bytes": log_size})
        stalled_for = time.monotonic() - last_progress
        corroborated_idle = (
            gpu_util is not None and gpu_util < 5
            and cpu_util is not None and cpu_util < 2
            and queue_remaining is not None
        )
        if stalled_for >= STALL_ALERT_SECONDS and corroborated_idle and not stall_sent:
            notify("POSSIBLE_GENERATION_STALL", {
                "shot": shot_number, "prompt_id": prompt_id, "stalled_seconds": round(stalled_for),
                "queue_remaining": queue_remaining, "gpu": gpu_line, "comfyui_cpu_percent": cpu_line,
                "log_bytes": log_size, "action": "notification_only; generation continues",
            })
            stall_sent = True
        if prompt_id in data:
            current = data[prompt_id]
            current_status = current.get("status", {})
            if current_status.get("status_str") == "error":
                raise RuntimeError("ComfyUI generation error: " + json.dumps(current_status, default=str)[:6000])
            if current_status.get("completed"):
                budget.finish("completed")
                return current

def stitch_shots(shot_paths, shot_limit):
    concat_list = OUT / "concat_shots.txt"
    prepared = []
    for index, source in enumerate(shot_paths):
        path = source
        if index > 0:
            trimmed = OUT / f"shot_{index+1:02d}_trimmed.mp4"
            run([
                "ffmpeg", "-y", "-i", str(source),
                "-vf", "select=not(eq(n\\,0)),setpts=N/(8*TB)",
                "-an", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                str(trimmed),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            path = trimmed
        prepared.append(path)
    concat_list.write_text("".join(f"file '{p.as_posix()}'\n" for p in prepared))
    final = OUT / ("wan22_six_shot_final.mp4" if shot_limit == 6 else "wan22_2shot_continuity_test.mp4")
    run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-vf", "fps=24,scale=480:832:force_original_aspect_ratio=increase,crop=480:832,setsar=1,format=yuv420p",
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-movflags", "+faststart",
        str(final),
    ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return final

try:
    local_receipt_snapshot = None
    if REPORT.is_file():
        try:
            local_receipt_snapshot = json.loads(REPORT.read_text())
        except Exception as local_receipt_error:
            print("LOCAL_RECEIPT_READ_WARNING=" + repr(local_receipt_error), flush=True)
    checkpoint_restore = restore_checkpoint_dataset(OUT, REPORT)
    print("CHECKPOINT_RESTORE_SUMMARY=" + json.dumps(checkpoint_restore), flush=True)
    # Capture the restored receipt before startup notifications save the fresh in-memory receipt.
    restored_receipt = None
    if REPORT.is_file():
        try:
            restored_receipt = json.loads(REPORT.read_text())
        except Exception as restored_receipt_error:
            print("RESTORED_RECEIPT_READ_WARNING=" + repr(restored_receipt_error), flush=True)
    startup_notice = notify("WAN22_PIPELINE_STARTED", {
        "shot_limit": SHOT_LIMIT, "resolution": f"{WIDTH}x{HEIGHT}",
        "checkpoint_dataset": "hrootwe/wan22-six-shot-checkpoints",
        "watchdog_policy": "notification_only",
    })
    receipt["notification_delivery"] = {"startup": startup_notice}
    save()
    by_shot = {}
    for candidate in (restored_receipt, local_receipt_snapshot):
        if candidate and candidate.get("model") == receipt["model"]:
            for item in candidate.get("shots", []):
                number = item.get("shot")
                if number is None:
                    continue
                prior = by_shot.get(number)
                if prior is None or str(item.get("completed_utc", "")) >= str(prior.get("completed_utc", "")):
                    by_shot[number] = item
    receipt["shots"] = [by_shot[k] for k in sorted(by_shot)]
    print("CHECKPOINTS_RECOVERED=" + str(len(receipt["shots"])), flush=True)
    if IMAGE_B64 == "MISSING_IMAGE_DATA" or IMAGE_B64.startswith("__CHARACTER_IMAGE_"):
        raise RuntimeError("Founder image was not injected into the private Kaggle kernel.")
    import torch
    import requests
    from PIL import Image

    receipt.update({"python": sys.version, "torch": torch.__version__, "cuda_available": torch.cuda.is_available()})
    if not torch.cuda.is_available():
        raise RuntimeError("Kaggle GPU unavailable.")
    props = torch.cuda.get_device_properties(0)
    receipt["gpu_name"] = torch.cuda.get_device_name(0)
    receipt["gpu_vram_gb"] = round(props.total_memory / 1024**3, 2)
    if props.total_memory < 14 * 1024**3:
        raise RuntimeError(f"Expected a 16GB-class GPU; found {receipt['gpu_vram_gb']} GB.")

    founder_path = OUT / "founder_reference.jpg"
    founder_path.write_bytes(base64.b64decode(IMAGE_B64))
    founder_image = Image.open(founder_path).convert("RGB")
    receipt["founder_reference"] = {"width": founder_image.width, "height": founder_image.height, "bytes": founder_path.stat().st_size}

    phase("INSTALLING_SYSTEM_DEPENDENCIES")
    run(["apt-get", "update", "-y"], stdout=subprocess.DEVNULL)
    run(["apt-get", "install", "-y", "ffmpeg"], stdout=subprocess.DEVNULL)
    comfy = Path(os.environ.get("WAN22_COMFYUI_DIR", str(OUT / "ComfyUI"))).expanduser()
    if not comfy.exists():
        comfy.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--depth", "1", "https://github.com/Comfy-Org/ComfyUI.git", str(comfy)])

    # Preserve the preinstalled CUDA-enabled torch/torchvision stack. Installing
    # ComfyUI's unpinned torch requirements can silently replace it with an
    # incompatible wheel and make the GPU disappear in Kaggle or Colab.
    requirements = []
    for raw_line in (comfy / "requirements.txt").read_text().splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        package = re.split(r"[<=>!~\\[]", line, maxsplit=1)[0].strip().lower()
        if package in {"torch", "torchvision"}:
            continue
        requirements.append(line)
    filtered_requirements = OUT / "comfyui-requirements-preserve-torch.txt"
    filtered_requirements.write_text("\\n".join(requirements) + "\\n")
    run([sys.executable, "-m", "pip", "install", "-r", str(filtered_requirements)])
    runtime_torch = subprocess.check_output(
        [sys.executable, "-c", "import json,torch; print(json.dumps({'version':torch.__version__,'cuda':torch.cuda.is_available()}))"],
        text=True, timeout=60,
    )
    torch_status = json.loads(runtime_torch.strip().splitlines()[-1])
    if not torch_status.get("cuda"):
        raise RuntimeError("ComfyUI dependency setup left the Python environment without CUDA-enabled PyTorch: " + runtime_torch)

    model_base = Path(os.environ.get("WAN22_COMFYUI_MODEL_DIR", "/tmp/ComfyUI_Storage/models")).expanduser()
    model_base.mkdir(parents=True, exist_ok=True)
    model_link = comfy / "models"
    if model_link.is_symlink():
        if model_link.resolve() != model_base.resolve():
            raise RuntimeError("Unexpected existing ComfyUI models symlink; refusing to overwrite.")
    elif model_link.exists():
        if any(model_base.iterdir()):
            raise RuntimeError("Both source and destination model folders exist; refusing destructive merge.")
        shutil.move(str(model_link), str(model_base))
        model_link.symlink_to(model_base, target_is_directory=True)
    else:
        model_link.symlink_to(model_base, target_is_directory=True)
    for folder in ("diffusion_models", "vae", "text_encoders"):
        (model_base / folder).mkdir(parents=True, exist_ok=True)

    phase("VALIDATING_PERSISTENT_MODEL_DATASET")
    cache_budget = PhaseBudget("model_cache_validation", int(os.environ.get("WAN22_CACHE_TIMEOUT_SECONDS", "300")), receipt, save)
    cache_info = mount_model_cache(model_base)
    receipt["model_cache"] = cache_info
    cache_budget.finish("cache_hit_all_weights")
    save()

    phase("STARTING_COMFYUI")
    init_budget = PhaseBudget("comfyui_initialization", INIT_TIMEOUT_SECONDS, receipt, save)
    log_handle = open(OUT / "comfyui.log", "w")
    proc = subprocess.Popen(
        [sys.executable, "main.py", "--listen", "127.0.0.1", "--port", "8188", "--lowvram", "--cpu-vae"],
        cwd=str(comfy), stdout=log_handle, stderr=subprocess.STDOUT,
    )
    base_url = "http://127.0.0.1:8188"
    init_started = time.monotonic()
    while time.monotonic() - init_started < INIT_TIMEOUT_SECONDS:
        if proc.poll() is not None:
            raise RuntimeError("ComfyUI exited during initialization: " + (OUT / "comfyui.log").read_text(errors="replace")[-8000:])
        try:
            requests.get(base_url + "/system_stats", timeout=5).raise_for_status()
            init_budget.finish("ready")
            break
        except Exception:
            init_budget.checkpoint({"process_alive": proc.poll() is None})
            time.sleep(3)
    else:
        init_budget.finish("initialization_timeout")
        raise RuntimeError("ComfyUI initialization exceeded its independent timeout.")

    node_info_response = requests.get(base_url + "/object_info/WanImageToVideo", timeout=30)
    node_info_response.raise_for_status()
    node_info = node_info_response.json().get("WanImageToVideo", {})
    node_inputs = node_info.get("input", {})
    supported_inputs = set(node_inputs.get("required", {})) | set(node_inputs.get("optional", {}))
    if "ref_pad_image" not in supported_inputs:
        raise RuntimeError("Installed ComfyUI WanImageToVideo node does not expose ref_pad_image; refusing to run without dual-reference continuity.")

    founder_name = upload_image(base_url, founder_path, "founder_identity_reference.jpg")
    receipt["shots"] = receipt.get("shots", [])
    completed = {item.get("shot"): item for item in receipt["shots"] if item.get("status") == "SUCCESS"}
    shot_paths = []
    previous_final = founder_path

    for shot in SHOTS[:SHOT_LIMIT]:
        number = shot["id"]
        video_path = OUT / f"shot_{number:02d}.mp4"
        final_frame = OUT / f"shot_{number:02d}_final.png"
        existing = completed.get(number)
        current_start_sha256 = hashlib.sha256(previous_final.read_bytes()).hexdigest()
        checkpoint_chain_matches = bool(
            existing
            and existing.get("start_frame_sha256")
            and existing.get("start_frame_sha256") == current_start_sha256
        )
        checkpoint_files_valid = bool(
            existing
            and valid_mp4(video_path)
            and final_frame.is_file()
            and final_frame.stat().st_size >= 1000
        )
        recorded_final_sha256 = existing.get("final_frame_sha256") if existing else None
        checkpoint_final_matches = bool(
            checkpoint_files_valid
            and (
                not recorded_final_sha256
                or recorded_final_sha256 == hashlib.sha256(final_frame.read_bytes()).hexdigest()
            )
        )
        if checkpoint_chain_matches and checkpoint_final_matches:
            print(
                f"RESUME_SKIP shot={number}; predecessor SHA-256 and checkpoint files validated",
                flush=True,
            )
            shot_paths.append(video_path)
            previous_final = final_frame
            continue
        if existing:
            reasons = []
            if not checkpoint_chain_matches:
                reasons.append("predecessor_frame_hash_mismatch_or_missing")
            if not checkpoint_files_valid:
                reasons.append("checkpoint_file_validation_failed")
            elif not checkpoint_final_matches:
                reasons.append("final_frame_hash_mismatch")
            print(
                f"RESUME_INVALIDATE shot={number}; reasons={','.join(reasons)}; regenerating this shot",
                flush=True,
            )

        prompt = (
            "Create one continuous cinematic anime-realism image-to-video shot for a premium 2027 AI-agent explainer. "
            "The adult male founder must remain exactly the same person as the persistent identity reference: same face, "
            "facial proportions, tousled dark hair, light stubble, age appearance, tailored dark navy three-piece suit, "
            "white shirt and black tie. Keep the same dark futuristic technology laboratory, workstation geometry, "
            "blue holographic lighting, props and spatial layout. No scene reset. "
            + shot["action"] + " Camera direction: " + shot["camera"] + ". "
            "Natural eye tracking, subtle breathing, physically coherent hand and shoulder movement, stable anatomy, "
            "premium cinematic anime realism, controlled motion, no cuts, no readable words, no logos, no watermark. "
            "Do not depict guaranteed income or instant wealth."
        )
        start_name = upload_image(base_url, previous_final, f"shot_{number:02d}_start.png")
        workflow = make_workflow(founder_name, start_name, prompt, 20261202 + number, f"wan22_shot_{number:02d}")
        submitted = requests.post(base_url + "/prompt", json={"prompt": workflow}, timeout=120)
        if not submitted.ok:
            raise RuntimeError(f"ComfyUI rejected shot {number}: {submitted.status_code} {submitted.text[:8000]}")
        prompt_id = submitted.json()["prompt_id"]
        phase("GENERATING_SHOT", shot=number, prompt_id=prompt_id, start_frame=str(previous_final), identity_reference=str(founder_path))
        history = wait_for_prompt(base_url, prompt_id, proc, number)
        meta = find_video_meta(history)
        query = urllib.parse.urlencode({
            "filename": meta["filename"], "subfolder": meta.get("subfolder", ""),
            "type": meta.get("type", "output"),
        })
        raw_path = OUT / f"shot_{number:02d}_raw.mp4"
        response = requests.get(base_url + "/view?" + query, timeout=300)
        response.raise_for_status()
        raw_path.write_bytes(response.content)
        run([
            "ffmpeg", "-y", "-i", str(raw_path),
            "-vf", "scale=480:832:force_original_aspect_ratio=increase,crop=480:832,setsar=1,format=yuv420p",
            "-r", str(FPS), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart",
            str(video_path),
        ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if not valid_mp4(video_path):
            raise RuntimeError(f"Shot {number} failed MP4 validation.")
        run(["ffmpeg", "-y", "-sseof", "-1", "-i", str(video_path), "-vf", "reverse", "-frames:v", "1", str(final_frame)],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if not final_frame.is_file() or final_frame.stat().st_size < 1000:
            raise RuntimeError(f"Shot {number} final-frame extraction failed.")

        record = {
            "shot": number, "status": "SUCCESS", "prompt_id": prompt_id,
            "video": video_path.name, "video_bytes": video_path.stat().st_size,
            "final_frame": final_frame.name, "final_frame_bytes": final_frame.stat().st_size,
            "start_frame": str(previous_final), "start_frame_sha256": current_start_sha256,
            "final_frame_sha256": hashlib.sha256(final_frame.read_bytes()).hexdigest(),
            "identity_reference": founder_path.name, "identity_reference_sha256": hashlib.sha256(founder_path.read_bytes()).hexdigest(),
            "prompt": prompt, "frames": FRAMES, "steps": STEPS, "seed": 20261202 + number,
            "qc": {"mp4_valid": True, "resolution": f"{WIDTH}x{HEIGHT}", "fps": FPS, "duration_seconds": inspect_mp4(video_path, FPS, (3.5, 4.6))["duration_seconds"], "full_decode": True, "final_frame_extracted": True},
            "completed_utc": datetime.now(timezone.utc).isoformat(),
        }
        receipt["shots"] = [x for x in receipt["shots"] if x.get("shot") != number] + [record]
        receipt["shots"].sort(key=lambda x: x["shot"])
        save()
        publish_budget = PhaseBudget(f"shot_{number:02d}_checkpoint_upload", int(os.environ.get("WAN22_CHECKPOINT_UPLOAD_ALERT_SECONDS", "900")), receipt, save)
        publish_result = publish_checkpoint_dataset(OUT, REPORT, number)
        publish_budget.finish("published")
        record["durable_dataset"] = publish_result
        receipt["shots"] = [record if x.get("shot") == number else x for x in receipt["shots"]]
        save()
        shot_paths.append(video_path)
        previous_final = final_frame
        print("SHOT_CHECKPOINT_SAVED=" + json.dumps(record), flush=True)

    final = stitch_shots(shot_paths, SHOT_LIMIT)
    final_duration_range = (22.0, 26.5) if SHOT_LIMIT == 6 else (7.0, 9.5)
    final_qc = inspect_mp4(final, 24, final_duration_range)
    receipt.update({
        "status": "WAN22_SIX_SHOT_SUCCESS" if SHOT_LIMIT == 6 else "WAN22_TWO_SHOT_CONTINUITY_SUCCESS",
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "output": final.name,
        "output_bytes": final.stat().st_size,
        "final_mp4_qc": final_qc,
        "note": f"{SHOT_LIMIT} sequential shots; previous final frame is the next start_image; founder identity image is ref_pad_image; boundary duplicate frames trimmed during stitching.",
    })
    finish_notice = notify("WAN22_PIPELINE_FINISHED", {
        "status": receipt["status"], "output": final.name, "output_bytes": final.stat().st_size,
        "successful_shots": len([x for x in receipt.get("shots", []) if x.get("status") == "SUCCESS"]),
    })
    receipt.setdefault("notification_delivery", {})["finished"] = finish_notice
    save()
    print(json.dumps(receipt, indent=2), flush=True)

except Exception as exc:
    extra = {}
    try:
        if (OUT / "comfyui.log").exists():
            extra["comfyui_log_tail"] = (OUT / "comfyui.log").read_text(errors="replace")[-24000:]
    except Exception as log_error:
        extra["comfyui_log_error"] = repr(log_error)
    try:
        extra["gpu_diagnostics"] = subprocess.check_output(["nvidia-smi"], text=True, stderr=subprocess.STDOUT, timeout=15)
    except Exception as gpu_error:
        extra["gpu_diagnostics_error"] = repr(gpu_error)
    receipt.update({
        "status": "FAILED", "error": repr(exc), "traceback": traceback.format_exc(),
        "finished_utc": datetime.now(timezone.utc).isoformat(), **extra,
    })
    save()
    failure_notice = notify("WAN22_PIPELINE_FAILED", {
        "error": repr(exc), "phase": receipt.get("phase"),
        "successful_shots": len([x for x in receipt.get("shots", []) if x.get("status") == "SUCCESS"]),
    })
    receipt.setdefault("notification_delivery", {})["failed"] = failure_notice
    save()
    print("FINAL_FAILURE_DIAGNOSTICS=" + json.dumps({
        "error": repr(exc), "gpu": extra.get("gpu_diagnostics", extra.get("gpu_diagnostics_error")),
        "comfyui_log_tail": extra.get("comfyui_log_tail", "")[-12000:],
    }, ensure_ascii=False), flush=True)
    print(json.dumps(receipt, indent=2), flush=True)
    raise
finally:
    try:
        if "proc" in globals() and proc.poll() is None:
            proc.terminate()
    except Exception:
        pass
