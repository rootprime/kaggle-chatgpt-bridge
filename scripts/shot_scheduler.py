"""Resumable shot scheduler for independently authorized compute allocations.

This module deliberately separates allocation policy from provider adapters. It
never rotates credentials merely because they belong to different personal
free-tier accounts. Only allocations declared under a permitted shared/project
entitlement may be registered.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol


PERMITTED_BASES = {
    "team_entitlement",
    "enterprise_entitlement",
    "paid_project_allocation",
    "provider_approved_shared_allocation",
    "self_hosted",
    "personal_free_account",
}


class QuotaExhausted(Exception):
    """The selected allocation has no usable quota for this request."""


class TransientProviderError(Exception):
    """A retryable provider or network failure."""


class InvalidShot(Exception):
    """The provider returned an artifact that failed validation."""


@dataclass(frozen=True)
class WorkerAllocation:
    worker_id: str
    provider: str
    allocation_id: str
    allocation_group: str
    authorization_basis: str
    credential_env: str
    space: str = "Lightricks/LTX-2.5"

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "WorkerAllocation":
        item = cls(**raw)
        if not all((item.worker_id, item.provider, item.allocation_id,
                    item.allocation_group, item.credential_env, item.space)):
            raise ValueError("Worker allocation has a blank required field")
        if item.authorization_basis not in PERMITTED_BASES:
            raise ValueError(
                f"Allocation {item.worker_id!r} is not eligible for shared scheduling; "
                "use a provider-authorized team/project allocation or self-hosted worker"
            )
        return item


def load_worker_registry(path: str | Path) -> list[WorkerAllocation]:
    """Load authorized allocation metadata; credentials remain in environment."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1 or not isinstance(payload.get("workers"), list):
        raise ValueError("Worker registry must use schema_version=1 and a workers list")
    workers = [WorkerAllocation.from_dict(row) for row in payload["workers"]]
    ids = [worker.worker_id for worker in workers]
    allocations = [worker.allocation_id for worker in workers]
    if len(ids) != len(set(ids)):
        raise ValueError("worker_id values must be unique")
    if len(allocations) != len(set(allocations)):
        raise ValueError("allocation_id values must be unique; duplicate credentials do not create capacity")
    spaces = [worker.space.rstrip("/") for worker in workers]
    if len(spaces) != len(set(spaces)):
        raise ValueError(
            "Each worker must target a distinct Hugging Face Space endpoint; "
            "different tokens against one Space do not create an independent worker"
        )
    personal_free = [worker for worker in workers
                     if worker.authorization_basis == "personal_free_account"]
    if len(personal_free) > 1:
        raise ValueError(
            "Only one personal Free Hugging Face allocation may be scheduled; "
            "personal Free accounts cannot be rotated to multiply per-account quotas"
        )
    return workers


class WorkerAdapter(Protocol):
    def check_quota(self, credential: str) -> float:
        """Return usable quota in provider-defined units; raise on unknown state."""

    def generate(self, shot_number: int, prompt: str, continuity_frame: str,
                 credential: str) -> dict[str, Any]:
        """Generate one shot and return artifact metadata."""


@dataclass
class JobState:
    job_id: str
    topic: str
    total_shots: int
    status: str = "PENDING"
    completed_shots: list[int] = field(default_factory=list)
    shot_records: list[dict[str, Any]] = field(default_factory=list)
    worker_history: list[dict[str, Any]] = field(default_factory=list)
    unavailable_workers: list[str] = field(default_factory=list)
    next_shot: int = 1
    last_error: str | None = None
    updated_at_utc: str | None = None

    @classmethod
    def load(cls, path: str | Path) -> "JobState":
        return cls(**json.loads(Path(path).read_text(encoding="utf-8")))

    def save(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        self.updated_at_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        payload = json.dumps(asdict(self), indent=2, sort_keys=True)
        fd, temp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp",
                                         dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, target)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)


class ShotScheduler:
    """Sequential, checkpoint-first scheduler with quota and transient failover."""

    def __init__(self, workers: list[WorkerAllocation],
                 adapters: dict[str, WorkerAdapter],
                 credential_env: dict[str, str] | None = None,
                 transient_retries: int = 1):
        self.workers = workers
        self.adapters = adapters
        self.credentials = credential_env if credential_env is not None else os.environ
        configured = [
            (worker.worker_id, self.credentials.get(worker.credential_env))
            for worker in workers
            if self.credentials.get(worker.credential_env)
        ]
        credential_values = [value for _, value in configured]
        if len(credential_values) != len(set(credential_values)):
            raise ValueError(
                "The same credential cannot be registered as multiple worker allocations; "
                "duplicate tokens do not create additional quota or capacity"
            )
        self.transient_retries = max(0, transient_retries)

    def _eligible_workers(self, excluded: set[str]) -> list[WorkerAllocation]:
        return [worker for worker in self.workers
                if worker.worker_id not in excluded
                and worker.worker_id in self.adapters
                and self.credentials.get(worker.credential_env)]

    def generate_one(
        self,
        state: JobState,
        state_path: str | Path,
        shot_number: int,
        prompt: str,
        continuity_frame: str,
    ) -> tuple[dict[str, Any], WorkerAllocation] | None:
        """Generate one shot with persisted worker failover; does not checkpoint the artifact."""
        state.status = "RUNNING"
        state.next_shot = shot_number
        state.save(state_path)
        excluded = set(state.unavailable_workers)
        while True:
            candidates = self._eligible_workers(excluded)
            if not candidates:
                state.status = "WAITING_FOR_ELIGIBLE_WORKER"
                state.last_error = "No eligible authorized allocation has usable quota and credentials."
                state.save(state_path)
                return None

            selected = None
            for worker in candidates:
                try:
                    remaining = self.adapters[worker.worker_id].check_quota(
                        self.credentials[worker.credential_env]
                    )
                except QuotaExhausted as exc:
                    state.worker_history.append({
                        "worker_id": worker.worker_id, "shot": shot_number,
                        "event": "QUOTA_EXHAUSTED", "error": str(exc)[:500],
                    })
                    excluded.add(worker.worker_id)
                    state.unavailable_workers = sorted(excluded)
                    state.save(state_path)
                    continue
                except Exception as exc:
                    state.worker_history.append({
                        "worker_id": worker.worker_id, "shot": shot_number,
                        "event": "QUOTA_PREFLIGHT_FAILED", "error": str(exc)[:500],
                    })
                    excluded.add(worker.worker_id)
                    state.unavailable_workers = sorted(excluded)
                    state.save(state_path)
                    continue
                if remaining <= 0:
                    state.worker_history.append({
                        "worker_id": worker.worker_id, "shot": shot_number,
                        "event": "QUOTA_EXHAUSTED",
                    })
                    excluded.add(worker.worker_id)
                    state.unavailable_workers = sorted(excluded)
                    state.save(state_path)
                    continue
                selected = worker
                break

            if selected is None:
                continue

            adapter = self.adapters[selected.worker_id]
            credential = self.credentials[selected.credential_env]
            for attempt in range(self.transient_retries + 1):
                try:
                    raw = adapter.generate(
                        shot_number, prompt, continuity_frame, credential
                    )
                    state.worker_history.append({
                        "worker_id": selected.worker_id, "shot": shot_number,
                        "event": "GENERATION_RETURNED",
                    })
                    state.last_error = None
                    state.save(state_path)
                    return raw, selected
                except QuotaExhausted as exc:
                    state.worker_history.append({
                        "worker_id": selected.worker_id, "shot": shot_number,
                        "event": "QUOTA_EXHAUSTED_DURING_JOB",
                        "error": str(exc)[:500],
                    })
                    excluded.add(selected.worker_id)
                    state.unavailable_workers = sorted(excluded)
                    state.save(state_path)
                    break
                except TransientProviderError as exc:
                    if attempt < self.transient_retries:
                        continue
                    state.worker_history.append({
                        "worker_id": selected.worker_id, "shot": shot_number,
                        "event": "TRANSIENT_FAILURE", "error": str(exc)[:500],
                    })
                    excluded.add(selected.worker_id)
                    state.unavailable_workers = sorted(excluded)
                    state.save(state_path)
                    break
                except Exception as exc:
                    state.status = "FAILED"
                    state.last_error = f"{type(exc).__name__}: {exc}"[:1000]
                    state.save(state_path)
                    raise

    def checkpoint_shot(
        self,
        state: JobState,
        state_path: str | Path,
        shot_number: int,
        artifact_record: dict[str, Any],
        worker: WorkerAllocation,
    ) -> JobState:
        """Persist a validated durable artifact and its worker provenance."""
        if not isinstance(artifact_record, dict) or not artifact_record.get("artifact"):
            raise InvalidShot("A durable artifact record is required before checkpointing")
        record = dict(artifact_record)
        record.update({
            "shot": shot_number,
            "worker_id": worker.worker_id,
            "allocation_id": worker.allocation_id,
            "provider": worker.provider,
            "space": worker.space,
        })
        state.shot_records = [
            item for item in state.shot_records
            if int(item.get("shot", -1)) != shot_number
        ]
        state.shot_records.append(record)
        state.completed_shots = sorted(set(state.completed_shots + [shot_number]))
        state.worker_history.append({
            "worker_id": worker.worker_id, "shot": shot_number,
            "event": "SHOT_CHECKPOINTED",
        })
        state.next_shot = shot_number + 1
        state.status = "RUNNING"
        state.last_error = None
        state.save(state_path)
        return state

    def run(self, state: JobState, state_path: str | Path,
            prompt_for_shot: Callable[[int], str],
            continuity_frame_for_shot: Callable[[int], str],
            validate_and_checkpoint: Callable[[int, dict[str, Any], WorkerAllocation], dict[str, Any]]) -> JobState:
        state.status = "RUNNING"
        state.save(state_path)
        for shot in range(1, state.total_shots + 1):
            if shot in state.completed_shots:
                continue
            generated = self.generate_one(
                state, state_path, shot,
                prompt_for_shot(shot), continuity_frame_for_shot(shot),
            )
            if generated is None:
                return state
            raw, worker = generated
            try:
                record = validate_and_checkpoint(shot, raw, worker)
                self.checkpoint_shot(state, state_path, shot, record, worker)
            except Exception as exc:
                state.status = "FAILED"
                state.next_shot = shot
                state.last_error = f"{type(exc).__name__}: {exc}"[:1000]
                state.save(state_path)
                raise
        state.status = "ALL_SHOTS_COMPLETE"
        state.next_shot = state.total_shots + 1
        state.last_error = None
        state.save(state_path)
        return state
