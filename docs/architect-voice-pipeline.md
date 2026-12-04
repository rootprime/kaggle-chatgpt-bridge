# The Architect — Human-Performance Voice Conversion Pipeline

Status: **VOICE DIRECTION SELECTED; AUTHORIZED VOICE ASSETS REQUIRED BEFORE INFERENCE**

This document defines the voice system for The Architect. Default source strategy is selected: use a consenting professional human voice performer for each script, and a separately authorized target-speaker reference/model to establish The Architect's stable converted vocal identity. Do not use the user's voice by default. The two-speaker conversion arrangement must be permissioned for recording, conversion, model training (if applicable), storage, commercial use, and publication.

## Non-negotiable requirements

- No text-to-speech in the final narration path, including edge-tts, cloud TTS, or locally synthesized speech.
- Every spoken narration must originate from a real human performance recorded for the specific script.
- AI voice conversion may change vocal identity only when the source speaker has explicitly authorized recording use and conversion/model training.
- Convert the approved human performance first; generate lip synchronization and facial performance from the final converted audio.
- Never substitute a synthetic voice if the source recording, conversion model, or conversion service is unavailable.
- No voice model may imitate a real identifiable person without that person's explicit permission.
- Keep raw recordings, training data, converted voice assets, and model checkpoints private. Do not publish them as workflow artifacts by default.

## Target vocal identity

**The Architect** should sound like a real, thoughtful presenter:
- Adult masculine voice, medium-low register; warm, lightly textured, not artificially bass-heavy.
- Clear international English pronunciation.
- Conversational cadence with natural breathing, pauses, emphasis, and dynamic intensity.
- Intelligent, curious, composed, approachable and confident.
- Avoid announcer delivery, exaggerated cinematic bass, constant excitement, metallic artifacts, over-smoothing, and robotic timing.

The target identity is a fictional vocal profile, not an imitation of a celebrity or other identifiable person. Select a consenting target speaker whose natural voice matches this profile; do not select or clone a real person's voice without explicit authorization.

## Proposed architecture

```text
Approved script + delivery notes
          |
          v
Human recording (WAV, dry/isolated)
          |
          v
Recording validation and cleanup
          |
          v
Authorized voice conversion (RVC / Applio candidate)
          |
          v
Converted-voice QC and human approval
          |
          +---- FAIL / NO RECORDING ----> STOP; request source audio
          |
          v
Approved final voice master
          |
          +--> narration timing / word alignment
          |
          +--> audio-driven lip-sync
          |
          +--> expression and gesture direction
          |
          v
Video edit, captions, mix, technical + human QC
```

## Components and responsibilities

| Stage | Candidate | Responsibility |
|---|---|---|
| Recording | Phone or USB microphone; WAV/PCM | Capture a real performance |
| Audio inspection | FFmpeg, ffprobe, librosa | Validate duration, sample rate, clipping, silence and noise |
| Cleanup | FFmpeg filters; optional source-separation/denoise model | Conservative cleanup without destroying vocal texture |
| Voice conversion | RVC / Applio, subject to benchmark | Convert vocal identity while preserving the performance |
| Alignment | WhisperX or another word-level aligner, subject to benchmark | Derive word timings from the final converted audio |
| Lip synchronization | MuseTalk or another benchmarked model | Drive mouth motion from the final converted audio |
| Editing | FFmpeg | Assemble video, voice, music, captions and sound design |

These are candidates, not yet installed, validated, or approved for production. Select the implementation only after checking license, hardware needs, model provenance, data handling, and quality.

## Human recording specification

The default performance source is a consenting professional voice actor. The target-speaker reference must come from a separately consenting speaker or an explicitly licensed voice model whose terms permit voice conversion and commercial publication. No user decision is required for this default. Initial technical target:
- WAV, mono, PCM 16-bit or 24-bit, 44.1 kHz or 48 kHz.
- Quiet room, consistent microphone distance, no music or room reverb.
- Natural conversational delivery; do not force a deep voice or exaggerated acting.
- Record each script as a complete performance, including pauses and emphasis.
- Keep a clean unprocessed original and a separate processed copy.
- Record only with the speaker's informed permission for voice conversion and the intended content use.

Do not train a durable identity model from a tiny sample. First benchmark inference using an authorized, already available model or a properly licensed conversion workflow. If a custom voice model is required, follow that model's documented dataset requirements and obtain explicit dataset consent.

## Voice model decision gate

Before using or training a model, verify:
1. Speaker authorization covers conversion, model training (if any), storage, and publishing the resulting voice.
2. Model and dataset licenses permit the intended commercial/non-commercial use.
3. Inference can run within available compute without hidden paid API requirements.
4. Model does not require uploading private recordings to an unapproved third party.
5. Conversion preserves intelligibility, timing, emotion, consonants, breath and natural pitch movement.

RVC/Applio remains the first open-source candidate, subject to a real benchmark and license review. No third-party voice model may be used until its provenance and permissions are verified.

## Automated QC gates

Reject the converted recording if any of these fail:
- Speech is intelligible and complete; no missing words or clipped sentence endings.
- No obvious metallic, watery, phasey, robotic, or buzzy artifacts.
- No abnormal pitch jumps or unstable formants.
- Pauses, emphasis, rhythm and emotional intent remain close to the source performance.
- No clipping; peak and loudness are within the project's mastering targets.
- Duration and word timing are consistent with the script.
- The approved voice identity is consistent across episodes.

Automated checks can detect clipping, silence, duration, loudness and some spectral anomalies. A human listener must approve naturalness and identity; do not claim automated QC can prove these.

## Lip-sync and character performance

- Generate lip-sync only from the final converted master, never from the unconverted source.
- Derive phoneme/word timings from the final converted audio.
- Drive facial expressions and gestures from script delivery notes and audio timing.
- Keep gestures purposeful and anatomically plausible; do not animate hands continuously.
- Review mouth closure on bilabial sounds, vowel openness, pauses, eye contact, blinking, head movement and facial identity.
- If lip-sync quality fails, retry or change the animation method; do not alter the approved voice to fit a bad animation.

## Repository integration plan

1. Add a dedicated voice stage and a clear voice-source configuration.
2. Remove `edge-tts` from dependencies and remove the `edge_tts.Communicate(...)` narration generation call.
3. Require a real human recording input (private file or explicitly configured secure source).
4. Add conversion as a separate stage that outputs `voice_converted.wav`.
5. Make the converted recording the only narration input for alignment, lip-sync, captions and final mix.
6. Add a fail-closed guard: missing source recording, consent/configuration, conversion output, or QC approval stops production.
7. Keep voice recordings and model files out of public artifacts; use private storage with limited retention.
8. Add an explicit human approval checkpoint before a converted voice is used in a finished Short.

## Workflow integration status

The public `.github/workflows/ltx25-multishot-short.yml` has been changed to remove `edge-tts`, its import, and the synthesized narration call. It now produces `visual_preview.mp4`, `narration.txt`, and `narration_request.json` only. The preview is intentionally silent; it is not a final Short and is not publication-approved.

The private `rootprime/Audio` assembly workflow now expects that visual preview plus its `production_report.json` and `asset_provenance.json`. It requires a separately approved human narration artifact and a `visual_rights_review.json` attestation bound to the exact visual run and every asset SHA-256. A generic checkbox or an unverified checkpoint is not enough.

Until the human performance, consent permissions, visual rights review, factual review, and human visual/audio checks are complete, the pipeline must remain in `WAITING_FOR_APPROVED_NARRATION` or private-review state. No public upload is performed.

## First proof of concept

Once the authorized performer and target-speaker assets are obtained:
1. Capture a short, clean 8–12 second performance.
2. Convert it with one candidate model.
3. Compare source and converted audio for timing, emotion, clarity and artifacts.
4. Generate a short lip-sync sample from the converted audio.
5. Review voice naturalness, facial synchronization, gestures and identity.
6. Approve or reject before producing a full 30-second Short.

**Current decision:** use a consenting professional performer plus a separately authorized target voice identity. This production choice is locked; obtaining the required permissions and audio assets is an execution prerequisite, not a question to return to the user. No voice model has yet been trained and no recording has yet been obtained.
