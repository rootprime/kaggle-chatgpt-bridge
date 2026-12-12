# AI Short Production Orchestrator

This repository contains a checkpointed production pipeline for vertical anime-style YouTube Shorts, plus a separate packaging workflow for two independent Shorts.

## The Architect voice direction

The selected direction is human-performance voice conversion, not TTS. Every narration must originate from a real human performance, with explicit permission for recording, conversion, storage and intended publication. A conversion model may change vocal identity while preserving the performance.

See [The Architect voice pipeline](docs/architect-voice-pipeline.md) for the target voice, consent and privacy requirements, candidate components, QC gates, lip-sync order, and implementation steps. The voice-preparation workflow is currently maintained separately; secure transfer, authorized conversion and the final voice approval gate are not yet integrated into this production workflow. The active LTX workflow does not synthesize or mux narration. It emits `narration.txt` and a consent-gated `narration_request.json`, then stops at `WAITING_FOR_APPROVED_NARRATION`. The separate human-performance voice workflow is not yet integrated into final video assembly.

## Anonymous ZeroGPU recovery for the current six-shot Short

The workflow `.github/workflows/zerogpu-anonymous-six-shot.yml` resumes the preserved four-shot checkpoint and generates only shots 5 and 6 through the public `Lightricks/LTX-2.5` ZeroGPU Space. It sends no Hugging Face access token and does not spoof or rotate visitor identity.

- One inference request is submitted per run; completed shots and final frames are checkpointed in a 90-day Actions artifact.
- A daily schedule resumes the next missing shot. A 24-hour guard prevents duplicate submissions inside the anonymous quota window.
- The live Space uses an `xlarge` allocation. The 3-second, 512×896 portrait request is preflighted against its published reservation formula before submission.
- Quota/queue rejection is recorded as `WAITING_FOR_QUOTA`; it is never treated as a completed video.
- The final output is `zerogpu_anonymous_six_shot_final.mp4` at 480×854 and 24 fps, with a JSON receipt.

Hugging Face currently documents 2 minutes of daily GPU quota for unauthenticated ZeroGPU visitors. This is a recurring, resumable route, not unlimited compute; progress may take multiple daily windows.

## Submit a topic

1. Open **Issues → New issue → Produce a cinematic anime Short**.
2. Put the topic after the title prefix: `[LTX25 MULTISHOT] Your topic here`.
3. Submit the issue. The issue title is the authoritative topic input.
4. GitHub Actions first builds a topic-matched research brief from Crossref, arXiv and Wikipedia discovery APIs. Script generation is blocked if no sources are retrieved or the brief belongs to another topic. Cloudflare Workers AI then creates the script and six-scene storyboard from that brief; a deterministic pre-render gate rejects off-topic scripts, weak narration, duplicate scenes, and text-only/static-card directions.
5. The active production workflow uses the authenticated Hugging Face LTX-2.5 adapter. It does not currently implement an Agnes adapter or an automatic local motion-graphic fallback. Quota exhaustion leaves a resumable `WAITING_FOR_ELIGIBLE_WORKER` checkpoint; no alternative provider is silently substituted.
6. LTX requests are generated in portrait orientation (768×512 height×width) before normalization to 480×854. Completed shots and an atomic `recovery_state.json` are saved after each successful scene.
7. A six-shot visual-only preview is assembled. The workflow writes the narration script and a consent-gated human-performance request, but does not yet produce approved voice audio, captions, or a final muxed upload-ready MP4.
8. `script_quality_report.json` records the pre-render storyboard checks. `evaluation_history.jsonl` persists across checkpoint artifacts. Research, prompt provenance and visual review evidence are retained; factual, rights, voice and publication approval remain separate gates.
9. Download the `ltx25-multishot-short` artifact and inspect `visual_preview.mp4`, the six source shots and all QC evidence. This is a visual-review checkpoint, not a finished publishable Short.

Alternatively, open **Actions → LTX-2.5 multi-shot anime Short production → Run workflow** and enter a topic in the `topic` field.

## Package two final Shorts

Open **Actions → Package Final YouTube Shorts → Run workflow** and provide the four source run IDs. The defaults retain the existing two-video package inputs; replace them when packaging newer production runs. The issue-triggered `[PACKAGE FINAL SHORTS]` route remains available for the default inputs.

The packaging workflow:
- Downloads both polished videos and their source-footage artifacts.
- Creates thumbnails and draft YouTube metadata.
- Normalizes both videos to 1080×1920, 30 fps, H.264 video and AAC 48 kHz audio.
- Samples final videos at 1 fps, screens for near-black frames, long static/frozen spans and low-detail sections, and creates a contact sheet for human inspection.
- Enforces a 15–60 second duration, checks that each video and audio stream exists, measures audio levels, and rejects byte-identical Shorts.
- Writes `production_manifest.json` with source/output SHA-256 hashes and technical QC results.
- Uploads a review package as `youtube-shorts-publication-package`.

The final files are `short01_final.mp4` and `short02_final.mp4`. This is a technical gate, not a factual, licensing, voice-consent or subjective visual-quality approval. The manifest explicitly leaves those reviews required. The visual screening is a defect detector, not an aesthetic or character-consistency judge; the contact sheet and full-speed videos still need human review. Nothing is automatically uploaded to YouTube.

## Reliability rules

- Each checkpoint artifact carries its exact topic in `topic.txt`.
- A run restores only checkpoints whose topic matches the requested topic.
- Legacy checkpoints without topic identity are ignored.
- Scheduled retries resume the topic stored in the checkpoint instead of falling back to a hardcoded topic.
- A completed topic is not regenerated by scheduled retries.
- Ordinary repository commits do not trigger a new video-generation run.

## Current limitations

- Research discovery is implemented in `scripts/research_brief.py` and runs before script generation. It gathers topic-matched records from Crossref, arXiv and Wikipedia, stores source metadata/excerpts and a content hash, and refuses script generation when no usable source records are retrieved. These APIs provide discovery records, not proof: automated claim-level verification is not complete. Every factual claim still requires a human to inspect the linked full source, record evidence and approve the claim ledger. The workflow prohibits unsupported precise statistics, dates and predictions.
- The active PR #210 production workflow currently supports authenticated Hugging Face LTX-2.5 workers only. The Agnes fallback described in earlier documentation is not integrated into this active path. No automatic provider failover beyond independently authorized LTX allocations is available.
- VideoGen produced a 24-second vertical reference export, but its account page says production API access requires a paid plan. It is not a required backend, and no upgrade is assumed.
- The same adult male host character is retained across scenes. LTX conditions each shot on the previous final frame. The Agnes fallback uses keyframe conditioning through Cloudinary when its credentials are available; generation can still introduce facial or stylistic drift.
- Asset provenance is recorded in `asset_provenance.json` for fresh production runs and `asset_provenance_review.json` in the two-Short package. Unknown restored-checkpoint origins and unverified model terms remain explicit blockers; the manifest does not claim a license or publication approval. Human visual review, content fact-checking, asset-license/attribution review and voice approval remain required.
- YouTube upload and scheduling are not connected.

## Production artifacts

The production workflow uploads the silent visual preview, source shots, character reference, narration text/request, script plan, YouTube title/description/hashtag draft, topic identity, production report, and sampled QC frames. It does not yet upload an approved narration track, captioned final MP4, or final audio mix. The final packaging workflow adds normalized MP4s, thumbnails, draft metadata and the production manifest.
\n\nVisual QC uses sampled-frame OCR to block repeated text-heavy slide/card layouts, alongside black-frame, freeze and low-detail checks. OCR remains heuristic and human review is mandatory.\n