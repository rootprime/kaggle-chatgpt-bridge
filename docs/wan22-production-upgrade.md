# Wan 2.2 production pipeline upgrade

This branch is an implementation track only. It must not submit a Kaggle GPU run.

## Locked production target

- Wan 2.2 TI2V 5B FP16, ComfyUI.
- Portrait generation and final MP4: 480 x 832 (9:16).
- Six sequential shots, with checkpoint/resume at shot boundaries.
- Keep VideoX as a later optional enhancement path; it is not part of the current generation graph.

## Six-shot continuity contract

For every shot N:

1. Keep the approved Founder Base Character image as the persistent identity reference.
2. Use shot N-1's exact final decoded frame as the sequential start-frame reference (shot 1 uses the approved founder image as its start frame).
3. Pass these as distinct conditioning inputs. Never create a collage or silently substitute one for the other.
4. Preserve face, hair, stubble, navy three-piece suit, white shirt, black tie, lab geometry, props and lighting.
5. Give each shot an explicit action state, camera framing/movement, and transition instruction.
6. Save the generated clip, final frame, prompt, seed, settings, source-frame hash, identity-reference hash and QC result before advancing.
7. Resume from the first incomplete shot. Never regenerate previously accepted shots unless explicitly requested.
8. At stitching, inspect adjacent shot boundary frames and avoid duplicated boundary frames.

### Conditioning compatibility gate — native node support verified

The current ComfyUI `WanImageToVideo` schema documents both `start_image` and optional `ref_pad_image`.

- `start_image`: previous shot's exact final frame; this initializes the next sequence.
- `ref_pad_image`: persistent Founder Base Character image; its pixels are used for reference padding while the start frame anchors the immediate action state.

The node documentation describes `ref_pad_image` as SVI-style anti-drift padding and notes that it takes effect when `start_image` is also supplied. Use these as distinct image inputs; do not create a collage. Verify the installed ComfyUI runtime exposes this input before submitting a GPU job. This is reference conditioning, not a guarantee of perfect identity preservation; inspect the two-shot result.

## Persistent model Dataset

Required files (exact names and ComfyUI destinations):

- `diffusion_models/wan2.2_ti2v_5B_fp16.safetensors`
- `vae/wan2.2_vae.safetensors`
- `text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors`

Dataset target slug: `hrootwe/wan22-model-cache`.

Runtime requirements:

1. Attach the Dataset through Kaggle kernel metadata.
2. Locate its mount under `/kaggle/input` by exact expected filenames; do not assume a mount path without checking.
3. Verify each file exists and is non-empty; record byte size and SHA-256.
4. Link/copy files into ComfyUI's writable model tree without modifying the read-only Dataset.
5. Skip network downloads when all three cached files pass validation.
6. If any file is missing or invalid, stop with an explicit cache-integrity diagnostic. Do not silently trigger a multi-GB redownload.
7. Dataset bootstrap/update is a separate, explicit workflow. It must not run as a side effect of a video-generation dispatch.

Important: model files are large. A GitHub-hosted runner may not have enough disk space to download and stage the complete Dataset. Dataset bootstrap must use an environment with adequate storage and a verified Kaggle authentication path. Do not commit model weights to Git.

## Independent stage timeouts

Use separately configurable budgets:

- system dependency installation
- model cache validation / optional cache repair
- ComfyUI initialization and model loading
- prompt submission
- video sampling
- output retrieval and ffmpeg validation

Each phase records UTC start/end, elapsed seconds, last progress timestamp and diagnostics. The old single 60-minute watchdog must not govern download, initialization and generation as one combined stage. Do not invent a generation budget: calibrate it from an observed successful run at 480 x 832.

## Notification-only watchdog

The watchdog is observational. It must never terminate, cancel, kill, or interrupt a Kaggle process.

Monitor multiple signals:

- ComfyUI queue/history progress
- sampling/progress counters where available
- GPU utilization and VRAM allocation
- ComfyUI log growth
- process liveness and host memory

A momentary 0% GPU reading is not a stall. Notify only after a sustained no-progress window and corroborating signals. Record evidence, stall start, elapsed time and last observed progress. Continue monitoring after notification and notify again if activity resumes. Human approval is required for any stop/cancel action.

A notification channel must be configured and tested before claiming push notifications are working. Kaggle logs alone are diagnostic output, not a push notification.

## Failure handling and quality gates

- Save a structured receipt at every phase and every shot checkpoint.
- Preserve ComfyUI logs, GPU snapshots, exception traceback and last progress.
- A timeout or suspected stall is not a successful video.
- Validate the actual MP4 with ffprobe and confirm 480 x 832, playable duration and non-trivial file size.
- Validate the extracted final frame exists before marking a shot checkpoint complete.
- Never advance to shot N+1 until shot N passes basic output validation.
- No new GPU run until static checks pass and the required Dataset and notification prerequisites are satisfied.

## Two-shot gate before six-shot production

The generation workflow exposes a manual `shot_count` choice:

- `2` (default): generate two connected shots and produce `wan22_2shot_continuity_test.mp4`. Inspect the boundary and confirm the identity reference remains stable.
- `6`: resume accepted two-shot checkpoints and generate the remaining four shots, then produce `wan22_six_shot_final.mp4`.

The workflow source injects this value into the Kaggle kernel script; it does not change the kernel slug/title. A two-shot test is not labelled as a finished six-shot Short.

## Implementation order

1. Add cache discovery, integrity checks and model-path wiring.
2. Add separate phase timers and timeout settings.
3. Add notification-only watchdog and verify notification delivery.
4. Inspect Wan/ComfyUI support for separate identity conditioning.
5. Implement sequential shot manifest, exact last-frame handoff and resumable checkpoints.
6. Add stitching and continuity QC.
7. Run a two-shot 480 x 832 continuity test.
8. Only after acceptance, scale to six shots.

## Current known baseline

- Existing script downloads the three model files into `/tmp/ComfyUI_Storage/models` each fresh kernel session.
- Existing ComfyUI graph has one `WanImageToVideo.start_image` input.
- Existing generation loop polls for up to 60 minutes.
- Existing timeout is not a true notification system.
- Existing workflow's Kaggle kernel is `hrootwe/chatgpt-bridge-wan22-founder-i2v-7`.
- Last diagnostic run was manually stopped by the user; do not treat it as a completed video.
