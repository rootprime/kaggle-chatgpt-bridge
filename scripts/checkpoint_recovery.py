"""Pure helpers for selecting and restoring resumable production artifacts."""
from __future__ import annotations

import os
import re
import stat
import zipfile
from pathlib import Path
from typing import Any, Iterable


def normalize_topic(value: str | None) -> str:
    value = (value or "").replace("\\n", " ").strip()
    prefix = "[LTX25 MULTISHOT]"
    if value.startswith(prefix):
        value = value[len(prefix):].strip().lstrip(":").strip()
    if value.startswith("RUN_LTX25:"):
        value = value[len("RUN_LTX25:"):].strip()
    value = re.split(
        r"\s+[—–-]\s*(?:retry|rerun|resume|quota(?:\s+retry)?|after\s+(?:agnes|quota)|launch\s+production|extended\s+queue\s+attempt|research-grounded\s+six-shot\s+production|cinematic\s+regeneration(?:\s+retry)?).*$",
        value, flags=re.I, maxsplit=1
    )[0]
    return " ".join(value.split())[:400]


def contiguous_shot_count(names: Iterable[str], max_shots: int = 6) -> int:
    names = set(names)
    count = 0
    for idx in range(1, max_shots + 1):
        video = f"shots/shot_{idx}.mp4"
        frame = f"shots/shot_{idx}_last_frame.png"
        if any(name.endswith(video) for name in names) and any(name.endswith(frame) for name in names):
            count = idx
        else:
            break
    return count


def has_complete_shot_provenance(report: Any, shot_count: int) -> bool:
    if not isinstance(report, dict):
        return False
    records = report.get("shot_records", [])
    if not isinstance(records, list):
        return False
    by_shot = {
        int(item["shot"]): item
        for item in records
        if isinstance(item, dict) and str(item.get("shot", "")).isdigit()
    }
    return all(
        idx in by_shot
        and by_shot[idx].get("provider") not in (None, "", "UNKNOWN", "UNKNOWN_RESTORED_CHECKPOINT")
        and by_shot[idx].get("model") not in (None, "", "UNKNOWN")
        and by_shot[idx].get("prompt_sha256")
        for idx in range(1, shot_count + 1)
    )


def restored_scheduler_records(
    report_records: Any,
    completed_shots: Iterable[int],
    shots_dir: str | Path,
) -> list[dict[str, Any]]:
    """Rebuild scheduler checkpoint rows without discarding report provenance."""
    records = report_records if isinstance(report_records, list) else []
    by_shot = {
        int(item["shot"]): item
        for item in records
        if isinstance(item, dict) and str(item.get("shot", "")).isdigit()
    }
    restored = []
    for shot in sorted({int(value) for value in completed_shots}):
        source = by_shot.get(shot, {})
        row: dict[str, Any] = {
            "shot": shot,
            "artifact": str(Path(shots_dir) / f"shot_{shot}.mp4"),
            "restored_checkpoint": True,
        }
        for key in (
            "provider", "model", "prompt_sha256", "continuity_input",
            "continuity_output", "worker_id", "allocation_id",
        ):
            value = source.get(key)
            if value not in (None, ""):
                row[key] = value
        restored.append(row)
    return restored


def is_first_shot_checkpoint(report: Any, shot_count: int) -> bool:
    """Return true only for the explicitly completed one-shot production checkpoint."""
    return (
        shot_count == 1
        and isinstance(report, dict)
        and report.get("status") == "FIRST_SHOT_COMPLETE"
        and report.get("shots_generated") == 1
        and report.get("completed_shots") == [1]
        and has_complete_shot_provenance(report, 1)
    )


def select_best_checkpoint(candidates: list[tuple]) -> tuple | None:
    """Candidate tuple order remains (shot_count, created_at, size, ...)."""
    return max(candidates, key=lambda item: (item[0], item[1], item[2])) if candidates else None


def safe_extract_checkpoint(archive: zipfile.ZipFile, destination: str | Path) -> None:
    """Extract archive members only beneath destination; reject symlinks and traversal."""
    root = Path(destination).resolve()
    for member in archive.infolist():
        target = (root / member.filename).resolve()
        if os.path.commonpath((str(root), str(target))) != str(root):
            raise ValueError(f"Checkpoint archive contains an unsafe path: {member.filename!r}")
        mode = member.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise ValueError(f"Checkpoint archive contains a symlink: {member.filename!r}")
    archive.extractall(root)
