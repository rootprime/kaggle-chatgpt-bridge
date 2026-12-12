import json
import os
import tempfile
import unittest
from pathlib import Path

from scripts.shot_scheduler import (
    JobState, QuotaExhausted, ShotScheduler, WorkerAllocation,
    load_worker_registry,
)


class FakeAdapter:
    def __init__(self, quota=10, fail_quota_on=None):
        self.quota = quota
        self.fail_quota_on = fail_quota_on
        self.calls = []

    def check_quota(self, credential):
        return self.quota

    def generate(self, shot_number, prompt, continuity_frame, credential):
        self.calls.append((shot_number, prompt, continuity_frame, credential))
        if self.fail_quota_on == shot_number:
            raise QuotaExhausted("provider quota exhausted")
        return {"path": f"/artifacts/shot-{shot_number}.mp4"}


def allocation(worker_id, allocation_id, env_name):
    return WorkerAllocation(
        worker_id=worker_id, provider="test", allocation_id=allocation_id,
        allocation_group="approved-project", authorization_basis="self_hosted",
        credential_env=env_name, space=f"test-space/{worker_id}",
    )


class SchedulerTests(unittest.TestCase):
    def test_registry_rejects_personal_free_account_rotation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "workers.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "workers": [
                    {
                        "worker_id": "w1", "provider": "huggingface",
                        "allocation_id": "personal-1", "allocation_group": "personal",
                        "authorization_basis": "personal_free_account",
                        "credential_env": "HF_TOKEN_1", "space": "team/worker-one",
                    },
                    {
                        "worker_id": "w2", "provider": "huggingface",
                        "allocation_id": "personal-2", "allocation_group": "personal",
                        "authorization_basis": "personal_free_account",
                        "credential_env": "HF_TOKEN_2", "space": "team/worker-two",
                    },
                ],
            }))
            with self.assertRaises(ValueError):
                load_worker_registry(path)

    def test_registry_allows_independent_allocations_to_share_a_space(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "workers.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "workers": [
                    {
                        "worker_id": "w1", "provider": "huggingface",
                        "allocation_id": "project-1", "allocation_group": "approved-project",
                        "authorization_basis": "paid_project_allocation",
                        "credential_env": "TOKEN_1", "space": "team/shared-ltx-space",
                    },
                    {
                        "worker_id": "w2", "provider": "huggingface",
                        "allocation_id": "project-2", "allocation_group": "approved-project",
                        "authorization_basis": "paid_project_allocation",
                        "credential_env": "TOKEN_2", "space": "team/shared-ltx-space",
                    },
                ],
            }))
            workers = load_worker_registry(path)
            self.assertEqual(len(workers), 2)
            self.assertEqual(workers[0].space, workers[1].space)

    def test_scheduler_rejects_duplicate_credentials_for_multiple_workers(self):
        workers = [allocation("w1", "project-a", "TOKEN_A"),
                   allocation("w2", "project-b", "TOKEN_B")]
        with self.assertRaisesRegex(ValueError, "same credential"):
            ShotScheduler(
                workers, {"w1": FakeAdapter(), "w2": FakeAdapter()},
                {"TOKEN_A": "same-secret", "TOKEN_B": "same-secret"},
            )

    def test_registry_allows_one_personal_free_allocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "workers.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "workers": [{
                    "worker_id": "w1", "provider": "huggingface",
                    "allocation_id": "personal-1", "allocation_group": "personal",
                    "authorization_basis": "personal_free_account",
                    "credential_env": "HF_TOKEN_1", "space": "team/worker-one",
                }],
            }))
            self.assertEqual(len(load_worker_registry(path)), 1)

    def test_preflight_quota_exhaustion_routes_same_shot_and_frame_to_worker_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            workers = [allocation("w1", "project-a", "TOKEN_A"),
                       allocation("w2", "project-b", "TOKEN_B")]
            first = FakeAdapter(quota=0)
            second = FakeAdapter()
            scheduler = ShotScheduler(
                workers, {"w1": first, "w2": second},
                {"TOKEN_A": "secret-a", "TOKEN_B": "secret-b"},
            )
            state = JobState(job_id="preflight-failover", topic="topic", total_shots=3,
                             completed_shots=[1, 2])
            path = Path(tmp) / "state.json"
            raw, selected = scheduler.generate_one(
                state, path, 3, "prompt-3", "shot_2_last_frame.png"
            )
            self.assertEqual(raw["path"], "/artifacts/shot-3.mp4")
            self.assertEqual(selected.worker_id, "w2")
            self.assertEqual(first.calls, [])
            self.assertEqual(second.calls, [(3, "prompt-3", "shot_2_last_frame.png", "secret-b")])
            self.assertEqual(state.completed_shots, [1, 2])
            self.assertEqual(state.unavailable_workers, ["w1"])

    def test_quota_failure_fails_over_and_preserves_completed_shots(self):
        with tempfile.TemporaryDirectory() as tmp:
            workers = [allocation("w1", "project-a", "TOKEN_A"),
                       allocation("w2", "project-b", "TOKEN_B")]
            first = FakeAdapter(fail_quota_on=2)
            second = FakeAdapter()
            scheduler = ShotScheduler(
                workers, {"w1": first, "w2": second},
                {"TOKEN_A": "secret-a", "TOKEN_B": "secret-b"},
            )
            state = JobState(job_id="j1", topic="topic", total_shots=3)
            result = scheduler.run(
                state, Path(tmp) / "state.json",
                lambda n: f"prompt-{n}",
                lambda n: f"frame-{n-1}",
                lambda n, raw, worker: {"artifact": raw["path"]},
            )
            self.assertEqual(result.status, "ALL_SHOTS_COMPLETE")
            self.assertEqual(result.completed_shots, [1, 2, 3])
            self.assertEqual([x[0] for x in first.calls], [1, 2])
            self.assertEqual([x[0] for x in second.calls], [2, 3])
            self.assertEqual(JobState.load(Path(tmp) / "state.json").completed_shots, [1, 2, 3])

    def test_resume_skips_existing_completed_shots(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = allocation("w1", "local-a", "TOKEN_A")
            adapter = FakeAdapter()
            scheduler = ShotScheduler([worker], {"w1": adapter}, {"TOKEN_A": "secret"})
            state = JobState(job_id="j2", topic="topic", total_shots=3,
                             completed_shots=[1], shot_records=[{"shot": 1, "artifact": "/a"}])
            result = scheduler.run(
                state, Path(tmp) / "state.json",
                lambda n: f"prompt-{n}", lambda n: f"frame-{n-1}",
                lambda n, raw, selected: {"artifact": raw["path"]},
            )
            self.assertEqual(result.completed_shots, [1, 2, 3])
            self.assertEqual([x[0] for x in adapter.calls], [2, 3])

    def test_generate_one_persists_quota_failover_and_returns_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            workers = [allocation("w1", "project-a", "TOKEN_A"),
                       allocation("w2", "project-b", "TOKEN_B")]
            first = FakeAdapter(fail_quota_on=1)
            second = FakeAdapter()
            scheduler = ShotScheduler(
                workers, {"w1": first, "w2": second},
                {"TOKEN_A": "secret-a", "TOKEN_B": "secret-b"},
            )
            state = JobState(job_id="j4", topic="topic", total_shots=1)
            path = Path(tmp) / "state.json"
            raw, selected = scheduler.generate_one(
                state, path, 1, "prompt", "character.png"
            )
            self.assertEqual(raw["path"], "/artifacts/shot-1.mp4")
            self.assertEqual(selected.worker_id, "w2")
            self.assertEqual(state.unavailable_workers, ["w1"])
            restored = JobState.load(path)
            self.assertEqual(restored.unavailable_workers, ["w1"])

    def test_checkpoint_shot_records_artifact_and_worker_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = allocation("w1", "project-a", "TOKEN_A")
            scheduler = ShotScheduler([worker], {"w1": FakeAdapter()}, {"TOKEN_A": "secret"})
            state = JobState(job_id="j5", topic="topic", total_shots=1)
            path = Path(tmp) / "state.json"
            scheduler.checkpoint_shot(
                state, path, 1, {"artifact": "shots/shot_1.mp4"}, worker
            )
            restored = JobState.load(path)
            self.assertEqual(restored.completed_shots, [1])
            self.assertEqual(restored.shot_records[0]["worker_id"], "w1")
            self.assertEqual(restored.shot_records[0]["allocation_id"], "project-a")

    def test_missing_credentials_waits_without_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            worker = allocation("w1", "local-a", "TOKEN_A")
            adapter = FakeAdapter()
            scheduler = ShotScheduler([worker], {"w1": adapter}, {})
            state = JobState(job_id="j3", topic="topic", total_shots=1)
            result = scheduler.run(
                state, Path(tmp) / "state.json", lambda n: "p", lambda n: "f",
                lambda n, raw, selected: {"artifact": raw["path"]},
            )
            self.assertEqual(result.status, "WAITING_FOR_ELIGIBLE_WORKER")
            self.assertEqual(adapter.calls, [])


    def test_interruption_at_shot_three_resumes_from_shot_two_without_regeneration(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            worker = allocation("w1", "project-a", "TOKEN_A")
            first_attempt = FakeAdapter(fail_quota_on=3)
            first_scheduler = ShotScheduler(
                [worker], {"w1": first_attempt}, {"TOKEN_A": "secret-a"}
            )
            state = JobState(job_id="resume-e2e", topic="topic", total_shots=6)
            continuity = lambda n: "founder.png" if n == 1 else f"shot_{n-1}_last_frame.png"
            checkpoint = lambda n, raw, selected: {
                "artifact": f"shots/shot_{n}.mp4",
                "continuity_output": f"shot_{n}_last_frame.png",
                "prompt_sha256": f"prompt-hash-{n}",
            }

            interrupted = first_scheduler.run(
                state, path, lambda n: f"prompt-{n}", continuity, checkpoint
            )
            self.assertEqual(interrupted.status, "WAITING_FOR_ELIGIBLE_WORKER")
            self.assertEqual(interrupted.completed_shots, [1, 2])
            self.assertEqual([call[0] for call in first_attempt.calls], [1, 2, 3])
            self.assertEqual(first_attempt.calls[2][2], "shot_2_last_frame.png")
            self.assertEqual(
                [row["worker_id"] for row in interrupted.shot_records], ["w1", "w1"]
            )

            # A new workflow attempt rechecks quota instead of inheriting the
            # previous attempt's temporary worker exclusion.
            restored = JobState.load(path)
            restored.unavailable_workers = []
            second_attempt = FakeAdapter()
            second_scheduler = ShotScheduler(
                [worker], {"w1": second_attempt}, {"TOKEN_A": "secret-a"}
            )
            resumed = second_scheduler.run(
                restored, path, lambda n: f"prompt-{n}", continuity, checkpoint
            )

            self.assertEqual(resumed.status, "ALL_SHOTS_COMPLETE")
            self.assertEqual(resumed.completed_shots, [1, 2, 3, 4, 5, 6])
            self.assertEqual([call[0] for call in second_attempt.calls], [3, 4, 5, 6])
            self.assertEqual(second_attempt.calls[0][2], "shot_2_last_frame.png")
            self.assertEqual(
                [row["worker_id"] for row in resumed.shot_records], ["w1"] * 6
            )
            self.assertEqual(
                [row["allocation_id"] for row in resumed.shot_records],
                ["project-a"] * 6,
            )
            final_state = JobState.load(path)
            self.assertEqual(final_state.completed_shots, [1, 2, 3, 4, 5, 6])
            self.assertEqual(final_state.shot_records[0]["artifact"], "shots/shot_1.mp4")
            self.assertEqual(final_state.shot_records[1]["artifact"], "shots/shot_2.mp4")



if __name__ == "__main__":
    unittest.main()
