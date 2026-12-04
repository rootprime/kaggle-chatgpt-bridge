# Approved narration audio contract

This gate is the interface between the voice-production stage and video assembly. It deliberately does not generate or convert speech.

## Required inputs
- A private WAV/MP3 narration file created from a real human performance for the specific script.
- A private JSON authorization manifest. It must explicitly confirm permission for the source recording, voice conversion, target-voice use, and publication.

Example manifest (use a non-identifying asset ID; do not put a speaker's name or personal data in it):

```json
{
  "asset_id": "voice-asset-001",
  "source_type": "human_performance",
  "source_speaker_recording": true,
  "voice_conversion": true,
  "target_voice_use": true,
  "publication": true
}
```

The manifest is an operational attestation, not legal advice or independent proof of consent. Keep the signed consent record in restricted storage, not in this public repository.

## Gate
Run:

```bash
python scripts/audio_contract_qc.py \
  --audio /secure/path/approved_narration.wav \
  --authorization-manifest /secure/path/authorization.json \
  --report audio_contract_report.json
```

The gate fails closed if the source is missing, not explicitly a human performance, any permission is absent, duration is outside 5–180 seconds, sample rate is unsupported, channel count is unsupported, or sample peak exceeds -0.1 dBFS.

A PASS means only that the declared permissions and technical checks passed. It does not prove naturalness, voice identity, synchronization, or legal rights. A human reviewer must still listen and approve the result.

## Integration order
1. Approved script and delivery notes.
2. Human performance recording.
3. Recording cleanup and (only if authorized) voice conversion.
4. This contract gate.
5. Word alignment and lip-sync must use the final approved converted narration.
6. Mix narration with separately licensed music/SFX.
7. Video/audio sync QC and human publication sign-off.

No TTS or synthetic fallback is permitted in the production narration path. If an approved recording or conversion is unavailable, stop the production run.
