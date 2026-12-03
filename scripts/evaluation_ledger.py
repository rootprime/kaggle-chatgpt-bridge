#!/usr/bin/env python3
"""Append privacy-safe production metrics and deterministic improvement candidates."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path


def load_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_history(path: Path) -> list[dict]:
    records = []
    if not path.is_file():
        return records
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
            if isinstance(item, dict):
                records.append(item)
        except json.JSONDecodeError:
            continue
    return records


def build_record(root: Path, run_id: str) -> dict:
    production = load_json(root / "production_report.json")
    research = load_json(root / "research_brief.json")
    provenance = load_json(root / "asset_provenance.json")
    visual = load_json(root / "visual_qc_report.json")
    script_quality = load_json(root / "script_quality_report.json")
    recovery = load_json(root / "recovery_state.json")
    plan = load_json(root / "script_plan.json")
    shots = production.get("shot_records", [])
    if not isinstance(shots, list):
        shots = []
    sources = research.get("sources", [])
    if not isinstance(sources, list):
        sources = []
    unresolved = provenance.get("unresolved_item_count")
    if unresolved is None:
        unresolved = sum(len(x.get("unresolved_items", [])) for x in provenance.get("sources", []) if isinstance(x, dict))
    provenance_sources = provenance.get("sources", [])
    voice_assets = [
        asset
        for source in provenance_sources if isinstance(source, dict)
        for asset in source.get("assets", []) if isinstance(asset, dict)
        if asset.get("asset_type") == "narration_audio"
    ]
    voice_providers = sorted({str(x.get("provider_or_origin", "UNKNOWN")) for x in voice_assets})
    voice_models = sorted({str(x.get("model_or_method", "UNKNOWN")) for x in voice_assets})
    voice_rights = sorted({str(x.get("license_review_status", "UNVERIFIED")) for x in voice_assets})
    visual_warnings = visual.get("warnings", [])
    if not isinstance(visual_warnings, list):
        visual_warnings = []
    shot_providers = [str(x.get("provider", "UNKNOWN")) for x in shots if isinstance(x, dict)]
    fallback_shots = sum("fallback" in x.casefold() or "local motion" in x.casefold() for x in shot_providers)
    unknown_provider_shots = sum(x.startswith("UNKNOWN") for x in shot_providers)
    output_hash = sha256(root / "final_short.mp4")
    return {
        "schema_version": 1,
        "run_id": run_id,
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "topic": production.get("topic") or research.get("topic") or plan.get("topic"),
        "production_status": production.get("status", "MISSING"),
        "research_status": research.get("status", "MISSING"),
        "research_source_count": len(sources),
        "research_brief_sha256": research.get("content_sha256") or plan.get("research_brief_sha256"),
        "script_prompt_version": plan.get("script_prompt_version", "UNVERSIONED"),
        "script_prompt_sha256": plan.get("script_prompt_sha256"),
        "shot_count": len(shots),
        "shot_prompt_sha256": [x.get("prompt_sha256") for x in shots if isinstance(x, dict) and x.get("prompt_sha256")],
        "shot_providers": shot_providers,
        "fallback_shot_count": fallback_shots,
        "unknown_provider_shot_count": unknown_provider_shots,
        "recovery_status": recovery.get("status", "MISSING"),
        "provider_retry_count": recovery.get("provider_retry_count", 0),
        "script_quality_status": script_quality.get("status", "MISSING"),
        "script_quality_error_count": len(script_quality.get("errors", [])),
        "visual_qc_status": visual.get("status", "MISSING"),
        "visual_warning_count": len(visual_warnings),
        "visual_warnings": visual_warnings[:20],
        "provenance_status": provenance.get("status", "MISSING"),
        "provenance_unresolved_item_count": unresolved,
        "voice_asset_count": len(voice_assets),
        "voice_providers": voice_providers,
        "voice_models": voice_models,
        "voice_rights_status": voice_rights,
        "voice_publication_clearance": bool(voice_assets) and all(x in ("APPROVED", "VERIFIED") for x in voice_rights),
        "final_video_sha256": output_hash,
        "human_review_required": True,
        "publication_approval": False,
    }


def make_candidates(history: list[dict]) -> list[dict]:
    recent = history[-5:]
    candidates = []
    if sum(int(x.get("fallback_shot_count", 0) or 0) > 0 for x in recent) >= 2:
        candidates.append({
            "area": "provider_reliability",
            "priority": "high",
            "evidence": "Local fallback was required in at least two of the last five runs.",
            "experiment": "Compare provider availability and latency by shot; tune the primary-provider schedule or quota window without increasing unbounded retries.",
            "approval_required": True,
        })
    if sum(x.get("script_quality_status") == "SCRIPT_QUALITY_BLOCKED" for x in recent) >= 2:
        candidates.append({
            "area": "script_generation",
            "priority": "high",
            "evidence": "The deterministic script gate blocked generated scripts in at least two of the last five runs.",
            "experiment": "Review the rejected narration/storyboards, adjust one prompt constraint at a time, and run the fixed script regression set before promoting a prompt version.",
            "approval_required": True,
        })
    if sum(int(x.get("visual_warning_count", 0) or 0) > 0 for x in recent) >= 2:
        candidates.append({
            "area": "visual_quality",
            "priority": "high",
            "evidence": "Visual screening warnings occurred in at least two of the last five runs.",
            "experiment": "Inspect the flagged contact sheets, identify recurring scene defects, then A/B-test one storyboard or motion-prompt change against the fixed benchmark.",
            "approval_required": True,
        })
    if sum(bool(x.get("voice_asset_count", 0)) and not x.get("voice_publication_clearance", False) for x in recent) >= 2:
        candidates.append({
            "area": "voice_integration_and_rights",
            "priority": "high",
            "evidence": "Narration assets were present but did not have verified publication clearance in multiple recent runs.",
            "experiment": "Connect the approved voice-conversion output to the production mix, record exact provider/model/source hashes, and require rights evidence before packaging.",
            "approval_required": True,
        })
    if sum(int(x.get("provenance_unresolved_item_count", 0) or 0) > 0 for x in recent) >= 2:
        candidates.append({
            "area": "asset_provenance",
            "priority": "high",
            "evidence": "Unresolved provider, checkpoint, or licensing records persist across multiple runs.",
            "experiment": "Capture provider/model metadata at asset creation and require terms review before publication packaging.",
            "approval_required": True,
        })
    if sum(int(x.get("research_source_count", 0) or 0) < 2 for x in recent) >= 2:
        candidates.append({
            "area": "research_coverage",
            "priority": "medium",
            "evidence": "Fewer than two research sources were recorded in multiple runs.",
            "experiment": "Expand independent source discovery and compare claim support before changing script generation.",
            "approval_required": True,
        })
    return candidates


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="output")
    parser.add_argument("--run-id", default=os.environ.get("CURRENT_RUN_ID") or os.environ.get("GITHUB_RUN_ID") or "local")
    args = parser.parse_args()
    root = Path(args.root)
    root.mkdir(parents=True, exist_ok=True)
    history_path = root / "evaluation_history.jsonl"
    history = read_history(history_path)
    record = build_record(root, str(args.run_id))
    # Workflow retries may execute the ledger step more than once; one record per run.
    history = [x for x in history if str(x.get("run_id")) != str(args.run_id)]
    history.append(record)
    history_path.write_text("".join(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n" for x in history[-100:]), encoding="utf-8")
    candidates = make_candidates(history)
    (root / "evaluation_record.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (root / "improvement_candidates.json").write_text(json.dumps({
        "based_on_runs": len(history[-5:]),
        "automatic_prompt_mutation": False,
        "candidates": candidates,
        "rule": "Candidates are evidence-backed experiments only; benchmark, human approval, and regression tests are required before changing production prompts or tools.",
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "EVALUATION_RECORDED",
        "run_id": record["run_id"],
        "history_records": len(history),
        "research_sources": record["research_source_count"],
        "shots": record["shot_count"],
        "visual_warnings": record["visual_warning_count"],
        "provenance_unresolved": record["provenance_unresolved_item_count"],
        "improvement_candidates": len(candidates),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
