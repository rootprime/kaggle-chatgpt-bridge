import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.checkpoint_recovery import (
    contiguous_shot_count,
    has_complete_shot_provenance,
    normalize_topic,
    safe_extract_checkpoint,
    select_best_checkpoint,
)


class CheckpointRecoveryTests(unittest.TestCase):
    def test_topic_normalization_matches_issue_and_retry_labels(self):
        self.assertEqual(
            normalize_topic("[LTX25 MULTISHOT]: Earn using AI agents in 2027 — retry 2"),
            "Earn using AI agents in 2027",
        )
        self.assertEqual(
            normalize_topic("RUN_LTX25: Earn using AI agents in 2027"),
            "Earn using AI agents in 2027",
        )
        self.assertEqual(
            normalize_topic("Earn using AI agents in 2027 — cinematic regeneration retry 3"),
            "Earn using AI agents in 2027",
        )

    def test_contiguous_prefix_stops_at_first_missing_video_or_frame(self):
        names = {
            "output/shots/shot_1.mp4", "output/shots/shot_1_last_frame.png",
            "output/shots/shot_2.mp4", "output/shots/shot_2_last_frame.png",
            "output/shots/shot_3.mp4",
            "output/shots/shot_4.mp4", "output/shots/shot_4_last_frame.png",
        }
        self.assertEqual(contiguous_shot_count(names, 6), 2)

    def test_provenance_requires_provider_model_and_prompt_hash_per_shot(self):
        complete = {
            "shot_records": [
                {"shot": n, "provider": "huggingface", "model": "LTX-2.5",
                 "prompt_sha256": f"hash-{n}"}
                for n in range(1, 3)
            ]
        }
        self.assertTrue(has_complete_shot_provenance(complete, 2))
        self.assertFalse(has_complete_shot_provenance(complete, 3))
        incomplete = {"shot_records": [
            {"shot": 1, "provider": "UNKNOWN", "model": "LTX-2.5",
             "prompt_sha256": "hash-1"}
        ]}
        self.assertFalse(has_complete_shot_provenance(incomplete, 1))
        self.assertFalse(has_complete_shot_provenance(None, 1))

    def test_checkpoint_selection_prefers_more_shots_then_newer_then_larger(self):
        older_complete = (4, "2026-12-10T10:00:00Z", 900, "older")
        newer_partial = (3, "2026-12-11T10:00:00Z", 9999, "partial")
        newer_complete_small = (4, "2026-12-11T09:00:00Z", 100, "newer")
        newest_tie_larger = (4, "2026-12-11T09:00:00Z", 200, "larger")
        self.assertEqual(
            select_best_checkpoint([
                older_complete, newer_partial, newer_complete_small, newest_tie_larger
            ]),
            newest_tie_larger,
        )
        self.assertIsNone(select_best_checkpoint([]))

    def test_safe_extract_restores_valid_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive_path = Path(tmp) / "valid.zip"
            destination = Path(tmp) / "out"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("output/shots/shot_1.mp4", b"video")
            with zipfile.ZipFile(archive_path) as archive:
                safe_extract_checkpoint(archive, destination)
            self.assertEqual(
                (destination / "output/shots/shot_1.mp4").read_bytes(), b"video"
            )

    def test_safe_extract_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive_path = Path(tmp) / "malicious.zip"
            destination = Path(tmp) / "out"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("../outside.txt", b"escape")
            with zipfile.ZipFile(archive_path) as archive:
                with self.assertRaises(ValueError):
                    safe_extract_checkpoint(archive, destination)
            self.assertFalse((Path(tmp) / "outside.txt").exists())


    def test_synthetic_artifact_selection_and_restore_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            candidates = []
            archives = {}
            for run_id, shot_count, created in (
                ("older", 1, "2026-12-10T10:00:00Z"),
                ("newer", 2, "2026-12-11T10:00:00Z"),
            ):
                archive_path = root / f"{run_id}.zip"
                report = {"status": "WAITING_FOR_ELIGIBLE_WORKER", "shot_records": [
                    {"shot": n, "provider": "huggingface", "model": "Lightricks/LTX-2.5",
                     "prompt_sha256": f"prompt-{n}"}
                    for n in range(1, shot_count + 1)
                ]}
                with zipfile.ZipFile(archive_path, "w") as archive:
                    archive.writestr("output/topic.txt", "Earn using AI agents in 2027")
                    archive.writestr("output/production_report.json",
                                     __import__("json").dumps(report))
                    for n in range(1, shot_count + 1):
                        archive.writestr(f"output/shots/shot_{n}.mp4", f"video-{n}".encode())
                        archive.writestr(f"output/shots/shot_{n}_last_frame.png",
                                         f"frame-{n}".encode())
                with zipfile.ZipFile(archive_path) as archive:
                    names = set(archive.namelist())
                    restored_report = __import__("json").loads(
                        archive.read("output/production_report.json")
                    )
                    actual_count = contiguous_shot_count(names, 6)
                    self.assertTrue(has_complete_shot_provenance(restored_report, actual_count))
                    candidate = (
                        actual_count, created, archive_path.stat().st_size,
                        archive_path, restored_report, run_id,
                    )
                    candidates.append(candidate)
                    archives[run_id] = archive_path

            best = select_best_checkpoint(candidates)
            self.assertEqual(best[-1], "newer")
            destination = root / "restored"
            with zipfile.ZipFile(archives[best[-1]]) as archive:
                safe_extract_checkpoint(archive, destination)
            self.assertEqual(
                (destination / "output/shots/shot_1.mp4").read_bytes(), b"video-1"
            )
            self.assertEqual(
                (destination / "output/shots/shot_2_last_frame.png").read_bytes(),
                b"frame-2",
            )


if __name__ == "__main__":
    unittest.main()
