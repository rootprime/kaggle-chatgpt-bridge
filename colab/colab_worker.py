#!/usr/bin/env python3
"""Pull-based Colab worker. Silent test video only; narration is never accessed."""
import base64,json,re,time,traceback
from datetime import datetime,timezone
from pathlib import Path
import requests,torch
BRIDGE="rootprime/kaggle-chatgpt-bridge"; PRIVATE="rootprime/Audio"
API="https://api.github.com"; MODEL="Wan-AI/Wan2.1-T2V-1.3B-Diffusers"
TOKEN=None; PIPE=None; S=requests.Session()
def h(): return {"Authorization":f"Bearer {TOKEN}","Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
def call(method,url,**kw):
 r=S.request(method,url,headers=h(),timeout=90,**kw); r.raise_for_status(); return r.json() if r.content else {}
def comment(n,body): call("POST",f"{API}/repos/{BRIDGE}/issues/{n}/comments",json={"body":body[:6000]})
def queue():
 xs=call("GET",f"{API}/repos/{BRIDGE}/issues",params={"state":"open","per_page":100,"sort":"created","direction":"asc"})
 return [x for x in xs if "pull_request" not in x and x.get("user",{}).get("login")=="rootprime" and (x.get("title") or "").startswith("[COLAB JOB]")]
def state(n):
 cs=call("GET",f"{API}/repos/{BRIDGE}/issues/{n}/comments",params={"per_page":100}); now=datetime.now(timezone.utc)
 for c in cs:
  # Only the repository owner may create worker state markers. Otherwise any
  # commenter could forge DONE/FAILED and permanently suppress a queued job.
  if c.get("user",{}).get("login") != "rootprime":
   continue
  b=c.get("body") or ""
  if "<!-- COLAB_DONE -->" in b or "<!-- COLAB_FAILED -->" in b: return True
  if "<!-- COLAB_LEASE -->" in b:
   t=datetime.fromisoformat(c["created_at"].replace("Z","+00:00"))
   if (now-t).total_seconds()<1200: return True
 return False
def upload(path,n,name):
 data=Path(path).read_bytes()
 if len(data)>80*1024*1024: raise ValueError("Output exceeds 80 MiB safety limit.")
 p=f"colab-worker/issue-{n}/{name}"
 z=call("PUT",f"{API}/repos/{PRIVATE}/contents/{p}",json={"message":f"Colab silent video result for issue #{n}","content":base64.b64encode(data).decode("ascii"),"branch":"main"})
 return z.get("content",{}).get("html_url",f"https://github.com/{PRIVATE}/blob/main/{p}")
def pipeline():
 global PIPE
 if PIPE is None:
  from diffusers import WanPipeline
  from diffusers.schedulers.scheduling_unipc_multistep import UniPCMultistepScheduler
  print("Loading",MODEL)
  PIPE=WanPipeline.from_pretrained(MODEL,torch_dtype=torch.float16,low_cpu_mem_usage=True)
  PIPE.scheduler=UniPCMultistepScheduler.from_config(PIPE.scheduler.config,flow_shift=5.0)
  PIPE.enable_model_cpu_offload()
 return PIPE
def run(issue):
 n=issue["number"]
 if state(n): return
 comment(n,"<!-- COLAB_LEASE -->\nColab worker claimed this job. Processing on the connected GPU.")
 try:
  body=issue.get("body") or ""; fence=chr(96)*3
  m=re.search(re.escape(fence+"json")+r"\s*(\{.*?\})\s*"+re.escape(fence),body,re.S)
  if not m: raise ValueError("Missing fenced JSON job specification.")
  spec=json.loads(m.group(1)); prompt=spec.get("prompt")
  if spec.get("task","wan21_t2v")!="wan21_t2v": raise ValueError("Unsupported task.")
  if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>1200: raise ValueError("Prompt must be 1–1200 characters.")
  if not torch.cuda.is_available(): raise RuntimeError("CUDA unavailable.")
  gpu=torch.cuda.get_device_name(0)
  from diffusers.utils import export_to_video
  import imageio.v3 as iio
  import numpy as np,gc
  seed=int(spec.get("seed",20261205)); gen=torch.Generator(device="cpu").manual_seed(seed); started=time.time()
  with torch.inference_mode():
   result=pipeline()(prompt=prompt.strip(),negative_prompt="static image, frozen pose, slideshow, flicker, jitter, deformed hands, extra limbs, text, watermark",height=832,width=480,num_frames=17,num_inference_steps=12,guidance_scale=5.0,generator=gen)
  frames=result.frames[0]; video=f"/content/colab_job_{n}.mp4"; export_to_video(frames,video,fps=8)
  del result,frames; gc.collect(); torch.cuda.empty_cache()
  first=None; count=0; diffs=[]
  for frame in iio.imiter(video,plugin="ffmpeg"):
   arr=np.asarray(frame).astype(np.float32)
   if first is None: first=arr
   if count in (4,8,12,16): diffs.append(float(np.mean(np.abs(arr-first))))
   count+=1
  size=Path(video).stat().st_size
  if count<15 or size<50000 or not diffs or max(diffs)<=1.0: raise RuntimeError(f"MP4 QC failed: frames={count}, bytes={size}, diffs={diffs}")
  receipt={"status":"VIDEO_GENERATED_AND_DECODED","issue":n,"model":MODEL,"gpu":gpu,"resolution":"480x832","frames_decoded":count,"fps":8,"duration_seconds":round(count/8,2),"generation_seconds":round(time.time()-started,2),"bytes":size,"frame_differences":diffs,"seed":seed,"audio":"none"}
  rp=f"/content/colab_job_{n}.json"; Path(rp).write_text(json.dumps(receipt,indent=2))
  vu=upload(video,n,"silent-video.mp4"); ru=upload(rp,n,"receipt.json")
  comment(n,"<!-- COLAB_DONE -->\nCOLAB JOB PASS\n"+f"GPU: {gpu}\nDecoded frames: {count}\nDuration: {count/8:.2f}s\nFrame-change QC: {diffs}\nPrivate video: {vu}\nReceipt: {ru}\nSilent clip only; no narration accessed.")
 except Exception as e:
  comment(n,f"<!-- COLAB_FAILED -->\nCOLAB JOB FAILED\n{type(e).__name__}: {str(e)[:1500]}")
  print("Job failed:",repr(e)); traceback.print_exc()
def main():
 global TOKEN
 from google.colab import userdata
 TOKEN=userdata.get("GH_TOKEN")
 if not TOKEN: raise RuntimeError("Missing Colab Secret GH_TOKEN.")
 user=call("GET",f"{API}/user")
 if user.get("login")!="rootprime": raise RuntimeError("Token must authenticate as rootprime.")
 print("Colab worker online; polling [COLAB JOB] issues every 30 seconds.")
 print("Results go only to private rootprime/Audio. Narration is never read.")
 while True:
  try:
   for issue in queue():
    if not state(issue["number"]): print("Processing issue",issue["number"]); run(issue)
  except KeyboardInterrupt: print("Worker stopped."); break
  except Exception as e: print("Polling error:",type(e).__name__,str(e)[:400])
  time.sleep(30)
if __name__=="__main__": main()
