#!/usr/bin/env python3
"""Deterministic pre-render quality gate for research-grounded six-scene Shorts.

A passing result is structural evidence only, never publication approval.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse


TEXT_ONLY_PATTERNS = (
    "title card", "static card", "text-only slide", "bullet list",
    "powerpoint", "slideshow", "typography-only", "text screen",
)


def tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", value.casefold()))


def similarity(left: str, right: str) -> float:
    a, b = tokens(left), tokens(right)
    if not a or not b:
        return 1.0
    return len(a & b) / len(a | b)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", required=True)
    parser.add_argument("--topic", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    plan_path = Path(args.plan)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    errors, warnings = [], []
    requested = " ".join(args.topic.split()).casefold()
    actual = " ".join(str(plan.get("topic", "")).split()).casefold()
    if actual != requested:
        errors.append("Script topic does not exactly match the requested topic.")

    narration = str(plan.get("narration", "")).strip()
    word_count = len(narration.split())
    if not 40 <= word_count <= 58:
        errors.append(f"Narration has {word_count} words; required range is 40-58.")

    scenes = plan.get("scenes")
    if not isinstance(scenes, list) or len(scenes) != 6:
        errors.append("Storyboard must contain exactly six scenes.")
        scenes = scenes if isinstance(scenes, list) else []

    sources = plan.get("research_sources", [])
    if not isinstance(sources, list) or len(sources) < 2:
        errors.append("Script must retain at least two research source records.")
        sources = sources if isinstance(sources, list) else []
    domains = {
        (urlparse(str(source.get("url", ""))).hostname or "").casefold()
        for source in sources if isinstance(source, dict) and source.get("url")
    }
    domains.discard("")
    if len(domains) < 2:
        errors.append("Research records must retain at least two distinct source domains.")

    beats, visuals = [], []
    text_only_scenes = []
    for index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            errors.append(f"Scene {index} is not an object.")
            continue
        beat = str(scene.get("beat", "")).strip()
        visual = str(scene.get("visual", "")).strip()
        if len(beat.split()) < 2:
            errors.append(f"Scene {index} has no meaningful story beat.")
        if len(visual.split()) < 8:
            errors.append(f"Scene {index} visual direction is too short for a distinct cinematic shot.")
        if any(pattern in visual.casefold() for pattern in TEXT_ONLY_PATTERNS):
            text_only_scenes.append(index)
        beats.append((index, beat))
        visuals.append((index, visual))

    duplicate_pairs = []
    for collection, label in ((beats, "beat"), (visuals, "visual direction")):
        for i, (left_index, left) in enumerate(collection):
            for right_index, right in collection[i + 1:]:
                score = similarity(left, right)
                if score >= 0.82:
                    duplicate_pairs.append({
                        "type": label,
                        "scenes": [left_index, right_index],
                        "jaccard_similarity": round(score, 3),
                    })
    if duplicate_pairs:
        errors.append("Two or more scenes are near-duplicates; make the storyboard visually distinct.")
    if text_only_scenes:
        errors.append(f"Text-only/static-card direction detected in scenes {text_only_scenes}.")

    report = {
        "schema_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "SCRIPT_QUALITY_BLOCKED" if errors else "SCRIPT_STRUCTURE_PASSED_HUMAN_FACT_CHECK_REQUIRED",
        "publication_approval": False,
        "topic_exact_match": actual == requested,
        "narration_word_count": word_count,
        "scene_count": len(scenes),
        "research_source_count": len(sources),
        "research_source_domains": sorted(domains),
        "duplicate_scene_pairs": duplicate_pairs,
        "text_only_scene_numbers": text_only_scenes,
        "errors": errors,
        "warnings": warnings,
        "script_sha256": hashlib.sha256(plan_path.read_bytes()).hexdigest(),
        "human_review_required": True,
        "limitations": [
            "Structural checks cannot establish factual accuracy or claim-level source support.",
            "A passing script still requires human review for clarity, originality, tone and topic relevance.",
        ],
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"], "narration_words": word_count,
        "scenes": len(scenes), "source_domains": len(domains),
        "errors": errors, "output": str(output),
    }, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
