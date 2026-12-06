import os, sys, json, time, base64, shutil, subprocess, urllib.request, urllib.parse, traceback
from pathlib import Path
from datetime import datetime, timezone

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
    phase("DOWNLOADING_MODEL_WEIGHTS")
    base = "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/"
    download(base+"diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", paths["diffusion_models"]/"wan2.2_ti2v_5B_fp16.safetensors")
    download(base+"vae/wan2.2_vae.safetensors", paths["vae"]/"wan2.2_vae.safetensors")
    download(base+"text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", paths["text_encoders"]/"umt5_xxl_fp8_e4m3fn_scaled.safetensors")
    receipt["weights"] = {k: round(v.stat().st_size/1e9,2) for k,v in [
        ("diffusion",paths["diffusion_models"]/"wan2.2_ti2v_5B_fp16.safetensors"),
        ("vae",paths["vae"]/"wan2.2_vae.safetensors"),
        ("text_encoder",paths["text_encoders"]/"umt5_xxl_fp8_e4m3fn_scaled.safetensors")
    ]}
    save()

    phase("STARTING_COMFYUI")
    port = 8188
    log = open(OUT/"comfyui.log","w")
    proc = subprocess.Popen([sys.executable,"main.py","--listen","127.0.0.1","--port",str(port),"--lowvram","--cpu-vae"],cwd=str(comfy),stdout=log,stderr=subprocess.STDOUT)
    import requests
    base_url=f"http://127.0.0.1:{port}"
    for _ in range(180):
        if proc.poll() is not None:
            raise RuntimeError("ComfyUI exited early: "+(OUT/"comfyui.log").read_text()[-5000:])
        try:
            requests.get(base_url+"/system_stats",timeout=3).raise_for_status()
            break
        except Exception:
            time.sleep(2)
    else:
        raise RuntimeError("ComfyUI API did not start in 6 minutes.")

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
      "8":{"class_type":"WanImageToVideo","inputs":{"positive":["5",0],"negative":["6",0],"vae":["3",0],"start_image":["7",0],"width":480,"height":832,"length":17,"batch_size":1}},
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
    for poll_index in range(240):
        time.sleep(15)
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
        if prompt_id in data:
            history=data[prompt_id]
            if history.get("status",{}).get("completed"):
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
    if not history:
        log_tail=(OUT/"comfyui.log").read_text(errors="replace")[-24000:] if (OUT/"comfyui.log").exists() else ""
        try:
            gpu_diag=subprocess.check_output(["nvidia-smi"],text=True,stderr=subprocess.STDOUT,timeout=15)
        except Exception as gpu_error:
            gpu_diag=repr(gpu_error)
        receipt.update({
            "status":"GENERATION_TIMEOUT",
            "finished_utc":datetime.now(timezone.utc).isoformat(),
            "comfyui_log_tail":log_tail,
            "gpu_diagnostics":gpu_diag,
            "host_memory_recent":memory_samples[-20:],
            "note":"Diagnostic timeout is recorded as a successful notebook execution so Kaggle persists the receipt; this is NOT a successful video generation."
        })
        save()
        print("COMFYUI_GENERATION_TIMEOUT_DIAGNOSTICS="+json.dumps({
            "log_tail":log_tail[-12000:],
            "gpu":gpu_diag,
            "memory":memory_samples[-5:]
        },ensure_ascii=False),flush=True)
        # Exit cleanly so Kaggle persists the receipt and diagnostic files.
        # The receipt status remains GENERATION_TIMEOUT, never SUCCESS.
        sys.exit(0)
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
      "note":"Low-memory tiled-VAE smoke test; 17 frames at 8fps; requires visual review for identity fidelity."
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
