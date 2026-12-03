#!/usr/bin/env python3
"""Create an explicit human sign-off checklist for the two-Short review package."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", default="package")
    args = parser.parse_args()
    root = Path(args.package)
    manifest_path = root / "production_manifest.json"
    visual_path = root / "visual_qc_report.json"
    provenance_path = root / "asset_provenance_review.json"
    if not manifest_path.is_file():
        raise SystemExit("Missing production_manifest.json; run technical QC first.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    shorts = manifest.get("shorts", [])
    if manifest.get("status") != "TECHNICAL_QC_PASSED_HUMAN_REVIEW_REQUIRED":
        raise SystemExit("Technical manifest is not in the expected review-ready state.")
    if len(shorts) != 2:
        raise SystemExit(f"Expected exactly two Shorts in the manifest; found {len(shorts)}.")
    if shorts[0].get("final_sha256") == shorts[1].get("final_sha256"):
        raise SystemExit("The two Shorts must be distinct before human review.")
    visual = {}
    if visual_path.is_file():
        visual = json.loads(visual_path.read_text(encoding="utf-8"))
    provenance = {}
    if provenance_path.is_file():
        provenance = json.loads(provenance_path.read_text(encoding="utf-8"))

    lines = [
        "# Human review and publication sign-off",
        "",
        "**Current state: NOT APPROVED — review and explicit sign-off are required.**",
        "",
        "This checklist is evidence for a human reviewer. A checked item must be verified by a person; CI cannot approve publication.",
        "",
        "## Technical outputs",
        "",
    ]
    for item in shorts:
        lines += [
            f"### {item.get('key', 'Short')}",
            f"- File: `{item.get('final_file', 'UNKNOWN')}`",
            f"- Duration: {item.get('duration_seconds', 'UNKNOWN')} seconds",
            f"- Format: {item.get('resolution', 'UNKNOWN')} / {item.get('fps', 'UNKNOWN')} fps / {item.get('video_codec', 'UNKNOWN')} / {item.get('audio_codec', 'UNKNOWN')} {item.get('audio_sample_rate', 'UNKNOWN')} Hz",
            f"- SHA-256: `{item.get('final_sha256', 'UNKNOWN')}`",
            "- [ ] Watch the complete Short with sound; verify opening, pacing, ending and no cut-off.",
            "- [ ] Confirm captions match the spoken narration and remain readable on a phone.",
            "- [ ] Confirm the visuals accurately represent each spoken claim and do not contain visual defects.",
            "",
        ]
    lines += [
        "## Content, voice and rights",
        "",
        "- [ ] Independently verify every factual claim against the cited research sources.",
        "- [ ] Confirm the script is original, on-topic and not misleading.",
        "- [ ] Confirm the voice source, conversion method, model identity and permission for the intended public/commercial use.",
        "- [ ] Confirm voice-model and training-data terms; an internal audition or successful conversion is not publication clearance.",
        "- [ ] Confirm every generated, stock, music and sound asset has documented usage rights and required attribution.",
        "- [ ] Confirm character identity, anatomy, continuity and visual consistency across all scenes.",
        "- [ ] Confirm no private recording, personal information, credentials or unintended identifying details appear in the video or metadata.",
        "",
        "## Automated evidence (not a substitute for review)",
        "",
        f"- Technical manifest: `{manifest.get('status', 'UNKNOWN')}`",
        f"- Visual QC: `{visual.get('status', 'NOT_RUN')}`",
        f"- Visual warning count: {len(visual.get('warnings', [])) if isinstance(visual.get('warnings', []), list) else 'UNKNOWN'}",
        f"- Asset provenance: `{provenance.get('status', 'NOT_RUN')}`",
        f"- Unresolved provenance items: {provenance.get('unresolved_item_count', 'UNKNOWN')}",
        "",
        "## Human decision",
        "",
        "- [ ] Approved for publication after all checks above are complete.",
        "- [ ] Rejected — changes required (record details below).",
        "",
        "Reviewer:",
        "Review date:",
        "Decision notes:",
        "",
        "**Publication automation is disabled. This package does not upload or publish either Short.**",
        "",
    ]
    output = root / "human_review_checklist.md"
    output.write_text("\n".join(lines), encoding="utf-8")
    print(f"PASS: created explicit human sign-off checklist at {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
