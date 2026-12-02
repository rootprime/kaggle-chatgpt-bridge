# The Architect — Human-Performance Voice Conversion Pipeline

Status: **DESIGN APPROVED; SOURCE RECORDING NOT YET SELECTED**

This document defines the voice system for The Architect. The voice source may later be the user's own recording or a consenting human voice actor. The pipeline must support either without changing the downstream video workflow.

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

The target identity is a direction, not a claim that a particular speaker or model already exists.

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

The recording checklist should be delivered after a source speaker is selected. Initial technical target:
- WAV, mono, PCM 16-bit or 24-bit, 44.1 kHz or 48 kHz.
- Quiet room, consistent microphone distance, no music or room reverb.
- Natural conversational delivery; do not force a deep voice or exaggerated acting.
- Record each script as a complete performance, including pauses and emphasis.
- Keep a clean unprocessed original and a separate processed copy.
- Record only with the speaker's informed permission for voice conversion and the intended content use.

Do not train a durable identity model from a tiny sample. First benchmark inference using an authorized, already available model or a properly licensed conversion workflow. If a custom voice model is required, follow that model's documented dataset requirements and obtain explicit dataset consent.

## Voice model decision gate

Before choosing or training a model, verify:
1. Speaker authorization covers conversion, model training (if any), storage, and publishing the resulting voice.
2. Model and dataset licenses permit the intended commercial/non-commercial use.
3. Inference can run within available compute without hidden paid API requirements.
4. Model does not require uploading private recordings to an unapproved third party.
5. Conversion preserves intelligibility, timing, emotion, consonants, breath and natural pitch movement.

No provider or model is considered selected merely because it appears in this design.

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

## Current workflow warning

The existing `.github/workflows/ltx25-multishot-short.yml` currently installs `edge-tts` and generates `voice.mp3` using the preset `en-US-GuyNeural`. That is a legacy TTS path and does **not** satisfy this design. Do not treat existing output as The Architect's approved voice.

The workflow should not be run for a publication-intended Short until the TTS call is replaced and the human-recording gate is implemented.

## First proof of concept

Once a source speaker is selected:
1. Capture a short, clean 8–12 second performance.
2. Convert it with one candidate model.
3. Compare source and converted audio for timing, emotion, clarity and artifacts.
4. Generate a short lip-sync sample from the converted audio.
5. Review voice naturalness, facial synchronization, gestures and identity.
6. Approve or reject before producing a full 30-second Short.

**Current decision:** voice source remains undecided. No recording, voice model, training dataset, or production run is authorized by this design document.
