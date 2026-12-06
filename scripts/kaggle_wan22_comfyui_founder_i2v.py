import os, sys, json, time, base64, shutil, subprocess, urllib.request, urllib.parse, traceback
from pathlib import Path
from datetime import datetime, timezone

# Runtime helper is copied beside main.py by the GitHub workflow.

OUT = Path("/kaggle/working")
OUT.mkdir(parents=True, exist_ok=True)
REPORT = OUT / "wan22_founder_i2v_receipt.json"
IMAGE_B64 = "__CHARACTER_IMAGE_BASE64__"

receipt = {
    "status": "BOOTSTRAP",
    "started_utc": datetime.now(timezone.utc).isoformat(),
    "model": "Wan2.2 TI2V 5B FP16 via ComfyUI",
    "task": "image-to-video",
    "source": "approved Founder Base Character reference image embedded by the GitHub workflow",
    "resolution": "480x832",
    "decode_mode": "temporal+spatial tiled CPU VAE",
    "vae_tile_size": 256,
    "vae_overlap": 64,
    "vae_temporal_size": 16,
    "vae_temporal_overlap": 4,
    "frames": 17,
    "steps": 8,
    "fps": 8,
    "public_tunnel": False,
}
def save():
    REPORT.write_text(json.dumps(receipt, indent=2))
def phase(name, **details):
    receipt.update({"phase": name, "phase_utc": datetime.now(timezone.utc).isoformat(), **details})
    save()
    print("PHASE_CHECKPOINT=" + json.dumps({"phase": name, **details}, ensure_ascii=False), flush=True)
def run(cmd, **kw):
    print("+", " ".join(map(str, cmd[:8])), flush=True)
    subprocess.run(cmd, check=True, **kw)
def download(url, dst):
    dst = Path(dst)
    if dst.exists() and dst.stat().st_size > 1024*1024:
        print("Using cached", dst.name, dst.stat().st_size, flush=True)
        return
    req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=180) as r, open(dst, "wb") as f:
        total = int(r.headers.get("Content-Length", "0"))
        done = 0
        while True:
            chunk = r.read(8*1024*1024)
            if not chunk: break
            f.write(chunk); done += len(chunk)
            if total: print(f"{dst.name}: {done/total:.0%}", flush=True)
    if dst.stat().st_size < 1024*1024:
        raise RuntimeError(f"Download too small: {dst}")
def api_json(url, data=None, files=None):
    import requests
    if files is not None:
        r = requests.post(url, files=files, timeout=180)
    else:
        r = requests.post(url, json=data, timeout=180) if data is not None else requests.get(url, timeout=30)
    r.raise_for_status()
    return r.json()

try:
    if IMAGE_B64 == "MISSING_IMAGE_DATA" or IMAGE_B64.startswith("__CHARACTER_IMAGE_"):
        raise RuntimeError("Founder image was not injected into the private Kaggle kernel.")
    import torch
    receipt.update({
        "python": sys.version,
        "torch": torch.__version__,
        "cuda_available": torch.cuda.is_available(),
    })
    if not torch.cuda.is_available():
        raise RuntimeError("Kaggle GPU unavailable.")
    props = torch.cuda.get_device_properties(0)
    receipt["gpu_name"] = torch.cuda.get_device_name(0)
    receipt["gpu_vram_gb"] = round(props.total_memory / 1024**3, 2)
    if props.total_memory < 14 * 1024**3:
        raise RuntimeError(f"Expected a 16GB-class GPU; found {receipt['gpu_vram_gb']} GB.")
    save()

    image_path = OUT / "founder_reference.jpg"
    image_path.write_bytes(base64.b64decode(IMAGE_B64))
    from PIL import Image
    im = Image.open(image_path).convert("RGB")
    receipt["reference_image"] = {"width": im.width, "height": im.height, "bytes": image_path.stat().st_size}
    save()

    phase("INSTALLING_SYSTEM_DEPENDENCIES")
    run(["apt-get","update","-y"], stdout=subprocess.DEVNULL)
    run(["apt-get","install","-y","ffmpeg"], stdout=subprocess.DEVNULL)
    comfy = Path("/kaggle/working/ComfyUI")
    if not comfy.exists():
        run(["git","clone","--depth","1","https://github.com/Comfy-Org/ComfyUI.git",str(comfy)])
    run([sys.executable,"-m","pip","install","-r",str(comfy/"requirements.txt")])

    model_base = Path("/tmp/ComfyUI_Storage/models")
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

    paths = {
        "diffusion_models": model_base/"diffusion_models",
        "vae": model_base/"vae",
        "text_encoders": model_base/"text_encoders",
        "input": comfy/"input",
    }
    for p in paths.values(): p.mkdir(parents=True, exist_ok=True)
    from wan22_runtime import mount_model_cache, PhaseBudget, notify
    phase("VALIDATING_PERSISTENT_MODEL_DATASET")
    cache_budget = PhaseBudget("model_cache_validation", int(os.environ.get("WAN22_CACHE_TIMEOUT_SECONDS", "300")), receipt, save)
    cache_info = mount_model_cache(model_base)
    receipt["model_cache"] = cache_info
    receipt["weights"] = {k: round(v["bytes"]/1e9, 2) for k, v in cache_info["files"].items()}
    cache_budget.finish("cache_hit_all_weights")
    save()
    print("MODEL_CACHE_VALIDATED=" + json.dumps(cache_info, ensure_ascii=False), flush=True)

    phase("STARTING_COMFYUI")
    init_budget = PhaseBudget("comfyui_initialization", int(os.environ.get("WAN22_INIT_TIMEOUT_SECONDS", "600")), receipt, save)
    port = 8188
    log = open(OUT/"comfyui.log","w")
    proc = subprocess.Popen([sys.executable,"main.py","--listen","127.0.0.1","--port",str(port),"--lowvram","--cpu-vae"],cwd=str(comfy),stdout=log,stderr=subprocess.STDOUT)
    import requests
    base_url=f"http://127.0.0.1:{port}"
    for _ in range(300):
        if proc.poll() is not None:
            raise RuntimeError("ComfyUI exited early: "+(OUT/"comfyui.log").read_text()[-5000:])
        try:
            requests.get(base_url+"/system_stats",timeout=3).raise_for_status()
            init_budget.finish("ready")
            break
        except Exception:
            init_budget.checkpoint({"comfyui_process_alive": proc.poll() is None})
            time.sleep(2)
    else:
        init_budget.finish("initialization_timeout")
        raise RuntimeError("ComfyUI API did not start within the separate initialization budget.")

    with open(image_path,"rb") as f:
        up=requests.post(base_url+"/upload/image",files={"image":("founder_reference.jpg",f,"image/jpeg")},data={"type":"input","overwrite":"true"},timeout=120)
    up.raise_for_status()
    uploaded=up.json()
    image_name=uploaded["name"]
    prompt = (
        "Create a cinematic anime image-to-video shot about earning through useful AI-agent services in 2027. "
        "Animate the exact same adult male founder shown in the supplied reference image. Preserve his identity, "
        "facial proportions, tousled dark hair, light stubble, confident expression, tailored dark navy three-piece "
        "suit, crisp white shirt and black tie exactly. Preserve the dark futuristic technology laboratory and blue "
        "holographic lighting. He studies a coordinated AI-agent workflow: research, content production and customer "
        "automation are represented by distinct abstract holographic panels with no readable words or numbers. "
        "He deliberately raises his right hand and connects the panels with one clear gesture; the system responds "
        "with flowing blue light connections and a completed project preview. Include visible eye tracking, natural "
        "finger articulation, subtle breathing and shoulder movement. Controlled slow camera push-in. Premium "
        "cinematic anime realism, stable face and anatomy, coherent physical motion, one continuous shot, no cuts, "
        "no readable text, no logos, no watermark. Do not depict guaranteed income or instant wealth."
    )
    negative = "face morphing, different person, changed hairstyle, changed clothing, extra people, duplicate face, extra fingers, malformed hands, deformed anatomy, jitter, flicker, abrupt cuts, text, subtitles, watermark, logo, low detail, blurry"
    workflow = {
      "1":{"class_type":"UNETLoader","inputs":{"unet_name":"wan2.2_ti2v_5B_fp16.safetensors","weight_dtype":"default"}},
      "2":{"class_type":"CLIPLoader","inputs":{"clip_name":"umt5_xxl_fp8_e4m3fn_scaled.safetensors","type":"wan","device":"default"}},
      "3":{"class_type":"VAELoader","inputs":{"vae_name":"wan2.2_vae.safetensors"}},
      "4":{"class_type":"ModelSamplingSD3","inputs":{"model":["1",0],"shift":8}},
      "5":{"class_type":"CLIPTextEncode","inputs":{"clip":["2",0],"text":prompt}},
      "6":{"class_type":"CLIPTextEncode","inputs":{"clip":["2",0],"text":negative}},
      "7":{"class_type":"LoadImage","inputs":{"image":image_name}},
      # Keep the identity reference and sequential start frame as separate inputs.
      # For shot 1 they are the same image; later shots replace node 13 with the prior shot's final frame.
      "13":{"class_type":"LoadImage","inputs":{"image":image_name}},
      "8":{"class_type":"WanImageToVideo","inputs":{"positive":["5",0],"negative":["6",0],"vae":["3",0],"start_image":["13",0],"ref_pad_image":["7",0],"width":480,"height":832,"length":17,"batch_size":1}},
      "9":{"class_type":"KSampler","inputs":{"model":["4",0],"positive":["8",0],"negative":["8",1],"latent_image":["8",2],"seed":20261202,"control_after_generate":"fixed","steps":8,"cfg":4.5,"sampler_name":"uni_pc","scheduler":"simple","denoise":1}},
      "10":{"class_type":"VAEDecodeTiled","inputs":{"samples":["9",0],"vae":["3",0],"tile_size":256,"overlap":64,"temporal_size":16,"temporal_overlap":4}},
      "11":{"class_type":"CreateVideo","inputs":{"images":["10",0],"fps":8}},
      "12":{"class_type":"SaveVideo","inputs":{"video":["11",0],"filename_prefix":"wan22_founder_i2v","format":"auto","codec":"auto"}}
    }
    phase("SUBMITTING_PROMPT")
    submitted=requests.post(base_url+"/prompt",json={"prompt":workflow},timeout=120)
    if not submitted.ok:
        diagnostic = {"http_status": submitted.status_code, "response": submitted.text[:12000], "comfyui_log_tail": (OUT/"comfyui.log").read_text(errors="replace")[-16000:]}
        receipt.update({"status":"COMFYUI_PROMPT_REJECTED","comfyui_validation":diagnostic})
        save()
        print("COMFYUI_PROMPT_REJECTED_DIAGNOSTICS="+json.dumps(diagnostic,ensure_ascii=False),flush=True)
        submitted.raise_for_status()
    prompt_id=submitted.json()["prompt_id"]
    phase("GENERATING", status="GENERATING", prompt_id=prompt_id, comfyui_local_only=True)
    history=None
    last_log_emit=0
    memory_samples=[]
    generation_budget = PhaseBudget("generation", int(os.environ.get("WAN22_GENERATION_ALERT_SECONDS", "3600")), receipt, save)
    stall_after = int(os.environ.get("WAN22_STALL_ALERT_SECONDS", "600"))
    last_progress_signature = None
    last_progress_change = time.monotonic()
    stall_notified = False
    def memory_snapshot():
        snap={"utc":datetime.now(timezone.utc).isoformat()}
        try:
            vals={}
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith(("MemTotal:","MemAvailable:","MemFree:","SwapFree:")):
                    k,v=line.split(":",1); vals[k]=int(v.strip().split()[0])
            snap["meminfo_kib"]=vals
        except Exception as mem_error: snap["meminfo_error"]=repr(mem_error)
        try:
            for cg in Path("/proc/self/cgroup").read_text().splitlines():
                if "::" in cg:
                    rel=cg.split("::",1)[1].lstrip("/")
                    base=Path("/sys/fs/cgroup")/rel
                    for name in ("memory.current","memory.max","memory.events"):
                        p=base/name
                        if p.exists(): snap[name]=p.read_text().strip()
                    break
        except Exception as cg_error: snap["cgroup_error"]=repr(cg_error)
        return snap
    poll_index = 0
    while True:
        time.sleep(15)
        poll_index += 1
        mem=memory_snapshot()
        memory_samples.append(mem)
        if len(memory_samples)>20: memory_samples=memory_samples[-20:]
        if poll_index % 4 == 0:
            receipt["host_memory_recent"]=memory_samples[-5:]
            save()
        # Detect a dead ComfyUI process before issuing another API request.
        exit_code=proc.poll()
        if exit_code is not None:
            log_tail=(OUT/"comfyui.log").read_text(errors="replace")[-24000:] if (OUT/"comfyui.log").exists() else ""
            try: gpu_diag=subprocess.check_output(["nvidia-smi"],text=True,stderr=subprocess.STDOUT,timeout=15)
            except Exception as gpu_error: gpu_diag=repr(gpu_error)
            receipt.update({"status":"COMFYUI_PROCESS_EXITED","comfyui_exit_code":exit_code,"comfyui_log_tail":log_tail,"gpu_diagnostics":gpu_diag,"host_memory_recent":memory_samples[-20:]})
            save()
            print("COMFYUI_PROCESS_EXITED_DIAGNOSTICS="+json.dumps({"exit_code":exit_code,"log_tail":log_tail[-12000:],"gpu":gpu_diag},ensure_ascii=False),flush=True)
            raise RuntimeError(f"ComfyUI exited during generation with code {exit_code}.")
        try:
            h=requests.get(base_url+"/history/"+prompt_id,timeout=30)
            h.raise_for_status()
            data=h.json()
        except requests.RequestException as api_error:
            if proc.poll() is not None:
                continue
            receipt["last_comfyui_api_error"]=repr(api_error)
            if poll_index % 8 == 0:
                print("COMFYUI_API_RETRY="+repr(api_error),flush=True)
            continue
        queue_remaining = None
        try:
            queue_response = requests.get(base_url + "/queue", timeout=10)
            if queue_response.ok:
                queue_data = queue_response.json()
                queue_remaining = len(queue_data.get("queue_running", [])) + len(queue_data.get("queue_pending", []))
        except Exception:
            pass
        try:
            gpu_line = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                text=True, timeout=10
            ).strip().splitlines()[0]
        except Exception:
            gpu_line = "unavailable"
        try:
            cpu_line = subprocess.check_output(
                ["ps", "-p", str(proc.pid), "-o", "%cpu=", "--no-headers"],
                text=True, timeout=5
            ).strip() or "0"
        except Exception:
            cpu_line = "unavailable"
        current_log_size = (OUT/"comfyui.log").stat().st_size if (OUT/"comfyui.log").exists() else 0
        active_history = data.get(prompt_id, {}) if isinstance(data, dict) else {}
        active_status = active_history.get("status", {}) if isinstance(active_history, dict) else {}
        progress_signature = json.dumps({
            "queue_remaining": queue_remaining,
            "log_size": current_log_size,
            "status_str": active_status.get("status_str"),
            "completed": active_status.get("completed"),
            "status_message_count": len(active_status.get("messages", [])) if isinstance(active_status.get("messages"), list) else None,
        }, sort_keys=True)
        if progress_signature != last_progress_signature:
            last_progress_signature = progress_signature
            last_progress_change = time.monotonic()
            if stall_notified:
                notify("GENERATION_ACTIVITY_RESUMED", {"prompt_id": prompt_id, "poll_index": poll_index, "queue_remaining": queue_remaining, "gpu": gpu_line, "log_bytes": current_log_size})
                stall_notified = False
        generation_budget.checkpoint({"poll_index": poll_index, "queue_remaining": queue_remaining, "gpu": gpu_line, "log_bytes": current_log_size})
        stalled_for = time.monotonic() - last_progress_change
        try:
            gpu_util = float(gpu_line.split(",")[0].strip())
        except Exception:
            gpu_util = None
        try:
            process_cpu = float(cpu_line)
        except Exception:
            process_cpu = None
        corroborated_idle = (
            gpu_util is not None and gpu_util < 5
            and process_cpu is not None and process_cpu < 2
            and queue_remaining is not None and queue_remaining > 0
        )
        # Notify only after no queue/log/status progress plus low GPU and process CPU.
        # CPU-side VAE decoding or active GPU work suppresses a stall alert.
        if stalled_for >= stall_after and corroborated_idle and not stall_notified:
            notify("POSSIBLE_GENERATION_STALL", {"prompt_id": prompt_id, "stalled_seconds": round(stalled_for), "queue_remaining": queue_remaining, "gpu": gpu_line, "comfyui_process_cpu_percent": cpu_line, "log_bytes": current_log_size, "action": "notification_only; generation continues"})
            stall_notified = True
        if prompt_id in data:
            history=data[prompt_id]
            if history.get("status",{}).get("completed"):
                generation_budget.finish("completed")
                break
            if history.get("status",{}).get("status_str")=="error":
                status_diag=history.get("status",{})
                log_tail=(OUT/"comfyui.log").read_text(errors="replace")[-24000:] if (OUT/"comfyui.log").exists() else ""
                receipt.update({"status":"COMFYUI_GENERATION_ERROR","comfyui_status":status_diag,"comfyui_log_tail":log_tail})
                save()
                print("COMFYUI_GENERATION_ERROR_DIAGNOSTICS="+json.dumps({"status":status_diag,"log_tail":log_tail[-12000:]},ensure_ascii=False),flush=True)
                raise RuntimeError(json.dumps(status_diag,default=str)[:4000])
        # Emit a rolling log tail into Kaggle's captured kernel log every two minutes.
        if poll_index % 8 == 0 and (OUT/"comfyui.log").exists():
            try:
                log_tail=(OUT/"comfyui.log").read_text(errors="replace")[-5000:]
                if log_tail and len(log_tail)>last_log_emit:
                    print("COMFYUI_ROLLING_LOG_TAIL="+log_tail[-5000:],flush=True)
                    last_log_emit=len(log_tail)
            except Exception: pass
    outputs=history.get("outputs",{})
    video_meta=None
    for node in outputs.values():
        # ComfyUI SaveVideo reports MP4 files in the legacy "images" list
        # with animated=true; some builds expose a dedicated "videos" list.
        candidates = list(node.get("videos", [])) + list(node.get("images", []))
        for candidate in candidates:
            filename = str(candidate.get("filename", "")).lower()
            if filename.endswith((".mp4", ".webm", ".mov", ".mkv")):
                video_meta=candidate
                break
        if video_meta:
            break
    if not video_meta:
        raise RuntimeError("ComfyUI completed without a recognised video file: "+json.dumps(outputs,default=str)[:4000])
    view_params=urllib.parse.urlencode({"filename":video_meta["filename"],"subfolder":video_meta.get("subfolder",""),"type":video_meta.get("type","output")})
    raw=OUT/"wan22_founder_raw.mp4"
    vr=requests.get(base_url+"/view?"+view_params,timeout=180)
    vr.raise_for_status(); raw.write_bytes(vr.content)
    final=OUT/"wan22_founder_i2v.mp4"
    run(["ffmpeg","-y","-i",str(raw),"-vf","scale=480:832:force_original_aspect_ratio=increase,crop=480:832,setsar=1,format=yuv420p","-r","24","-an","-c:v","libx264","-preset","veryfast","-crf","22","-movflags","+faststart",str(final)],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    probe=subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration,size:stream=codec_name,width,height,r_frame_rate","-of","json",str(final)],text=True)
    receipt.update({
      "status":"WAN22_FOUNDER_I2V_SUCCESS",
      "finished_utc":datetime.now(timezone.utc).isoformat(),
      "output":"wan22_founder_i2v.mp4",
      "output_bytes":final.stat().st_size,
      "ffprobe":json.loads(probe),
      "note":"480x832 low-memory smoke test; this single-shot baseline is not the six-shot production workflow."
    })
    save()
    print(json.dumps(receipt,indent=2),flush=True)
except Exception as e:
    extra={}
    try:
        if (OUT/"comfyui.log").exists():
            extra["comfyui_log_tail"]=(OUT/"comfyui.log").read_text(errors="replace")[-24000:]
    except Exception as log_error: extra["comfyui_log_read_error"]=repr(log_error)
    try: extra["gpu_diagnostics"]=subprocess.check_output(["nvidia-smi"],text=True,stderr=subprocess.STDOUT,timeout=15)
    except Exception as gpu_error: extra["gpu_diagnostics_error"]=repr(gpu_error)
    receipt.update({"status":"FAILED","error":repr(e),"traceback":traceback.format_exc(),"finished_utc":datetime.now(timezone.utc).isoformat(),**extra})
    save()
    print("FINAL_FAILURE_DIAGNOSTICS="+json.dumps({"error":repr(e),"comfyui_log_tail":extra.get("comfyui_log_tail","")[-12000:],"gpu":extra.get("gpu_diagnostics",extra.get("gpu_diagnostics_error"))},ensure_ascii=False),flush=True)
    print(json.dumps(receipt,indent=2),flush=True)
    raise
finally:
    try:
        if "proc" in globals() and proc.poll() is None: proc.terminate()
    except Exception: pass
