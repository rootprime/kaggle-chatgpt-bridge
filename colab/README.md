# Colab GitHub GPU worker

## Behaviour
- Colab polls open issues titled `[COLAB JOB]` authored by `rootprime`.
- Only a fixed Wan 2.1 T2V task is accepted; issue content is data, never executable code.
- MP4 decoding and frame-change QC run automatically.
- Silent MP4 and JSON receipt are stored in private `rootprime/Audio` under `colab-worker/`.
- Narration is never accessed. No public video upload or YouTube publication.

## One-time credential setup
Create a fine-grained GitHub token restricted to these repositories:
1. `rootprime/kaggle-chatgpt-bridge`: Issues — Read and write.
2. `rootprime/Audio` (private): Contents — Read and write.

Add it in Colab Secrets as `GH_TOKEN` and grant notebook access. Never put the token in notebook source, an issue, or chat. The worker verifies that it authenticates as `rootprime`.

## Start
Open `colab/colab_github_worker.ipynb` in Colab, select a T4 GPU, run cells in order, and leave the worker cell running. This is the only manual runtime activation: Google does not provide a supported way for GitHub Actions or ChatGPT to start/reconnect a user's authenticated free runtime.

## Queue format
Create an issue titled `[COLAB JOB] <description>` with a fenced JSON body:
```json
{"task":"wan21_t2v","prompt":"A cinematic anime founder walks through a futuristic workshop; the camera tracks smoothly beside him.","seed":20261205}
```
Only issues authored by `rootprime` are processed. The worker posts status comments and writes results to the private Audio repo.

## Limits
Free Colab can disconnect or be reclaimed. A job interrupted during model loading/generation may need to be requeued. The bridge cannot keep a Google runtime alive. Kaggle remains the independent fallback. T4 host RAM may still be insufficient for Wan model loading; such failures are posted to the queue issue.
