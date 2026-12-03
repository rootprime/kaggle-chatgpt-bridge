#!/usr/bin/env python3
"""Build auditable provenance manifests for generated Short production assets."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def build_one(root: Path) -> dict:
    report = read_json(root / "production_report.json")
    script = read_json(root / "script_plan.json")
    generation = read_json(root / "asset_generation_metadata.json")
    records = {int(x["shot"]): x for x in report.get("shot_records", [])
               if isinstance(x, dict) and str(x.get("shot", "")).isdigit()}
    assets = []
    unresolved = []

    def add(path: Path, kind: str, provider: str | None, model: str | None,
            prompt_hash: str | None, license_status: str, note: str = "") -> None:
        if not path.is_file():
            return
        item = {
            "path": str(path.relative_to(root)),
            "asset_type": kind,
            "sha256": sha256(path),
            "bytes": path.stat().st_size,
            "provider_or_origin": provider or "UNKNOWN",
            "model_or_method": model or "UNKNOWN",
            "prompt_sha256": prompt_hash,
            "license_review_status": license_status,
            "review_note": note,
        }
        assets.append(item)
        if not provider or not model:
            unresolved.append(item["path"])
        if license_status != "VERIFIED":
            unresolved.append(item["path"] + " (license/terms review)")

    ref_meta = generation.get("character_reference", {})
    add(root / "character_reference.png", "character_reference",
        ref_meta.get("provider"), ref_meta.get("model"), ref_meta.get("prompt_sha256"),
        ref_meta.get("license_review_status", "UNVERIFIED"),
        "Confirm model output terms and intended commercial/publication use.")

    shots_dir = root / "shots"
    if shots_dir.is_dir():
        for path in sorted(shots_dir.glob("shot_[0-9]*.mp4")):
            match = re.fullmatch(r"shot_(\d+)\.mp4", path.name)
            if not match:
                continue
            idx = int(match.group(1))
            record = records.get(idx, {})
            provider = record.get("provider")
            model = record.get("model") or provider
            prompt_hash = record.get("prompt_sha256")
            note = (
                "Provider, model and prompt hash captured; verify applicable model terms and publication rights."
                if provider and model and prompt_hash
                else "Restored checkpoint lacks complete provider/model/prompt provenance; recover original generation metadata."
            )
            add(path, "generated_video_shot", provider, model,
                prompt_hash, record.get("license_review_status", "UNVERIFIED"), note)

    # The voice track is intentionally reported, not modified: its replacement is
    # being handled by the separate authorized human-performance voice workflow.
    add(root / "voice.mp3", "narration_audio", "Legacy Microsoft Edge TTS",
        "en-US-GuyNeural (legacy pipeline)", None, "EXCLUDED_PENDING_VOICE_INTEGRATION",
        "Do not treat this as the approved Architect voice or publish it as such.")

    add(root / "original_score.wav", "music_audio", "Repository-generated procedural audio",
        "NumPy sine-oscillator score", None, "REVIEW_REQUIRED",
        "No third-party recording was intentionally sampled; verify code and usage context.")

    if not assets:
        unresolved.append("No media assets were found in this source artifact.")

    return {
        "source_root": str(root),
        "topic": report.get("topic") or script.get("topic"),
        "production_status": report.get("status", "UNKNOWN"),
        "research_brief_sha256": report.get("research_brief_sha256") or script.get("research_brief_sha256"),
        "assets": assets,
        "unresolved_items": sorted(set(unresolved)),
        "status": "PROVENANCE_RECORDED_REVIEW_REQUIRED" if assets else "PROVENANCE_MISSING",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", action="append", required=True,
                        help="Source artifact directory; repeat for multiple Shorts.")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    roots = [Path(x).resolve() for x in args.root]
    manifests = [build_one(root) for root in roots]
    unresolved = sum(len(item["unresolved_items"]) for item in manifests)
    result = {
        "schema_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "PROVENANCE_REVIEW_REQUIRED" if unresolved else "PROVENANCE_COMPLETE",
        "publication_approval": False,
        "source_count": len(manifests),
        "unresolved_item_count": unresolved,
        "sources": manifests,
        "human_review_checklist": [
            "Verify the exact provider/model and applicable terms for every generated image/video asset.",
            "Confirm commercial and platform publication rights for each model output.",
            "Verify that restored checkpoints retain their original provider, model and prompt records.",
            "Check any third-party footage, images, fonts, sound effects or music for license and attribution obligations.",
            "Keep voice consent and voice-model permissions in the separate voice approval record.",
            "Do not publish while any asset has UNKNOWN provenance or unverified rights.",
        ],
    }
    output = Path(args.output) if args.output else roots[0] / "asset_provenance.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": result["status"], "sources": len(manifests),
        "assets": sum(len(x["assets"]) for x in manifests),
        "unresolved_item_count": unresolved, "output": str(output),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
