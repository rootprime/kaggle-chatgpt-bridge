# LTX-2.5 worker registry

The production workflow now dispatches each missing shot through
`scripts/shot_scheduler.py`. The scheduler persists worker availability,
completed shots, and artifact provenance in `output/shot_scheduler_state.json`.
A shot is marked complete only after FFmpeg normalization and final-frame
extraction succeed.

## Default single-worker setup

No new secret is required when the existing `HF_TOKEN` secret is present.
The workflow creates a one-worker registry for that token automatically.
This is the ordinary single-allocation path.

## Multiple authorized allocations

To configure failover, add these GitHub Actions repository secrets:

- `LTX_WORKER_REGISTRY_JSON`: JSON registry described below.
- `LTX_TEAM_TOKEN_1`: credential for the first independently authorized team/project allocation.
- `LTX_TEAM_TOKEN_2`: credential for the second independently authorized team/project allocation.

Only add credentials that the provider has authorized for this shared workload.
A personal Free Hugging Face account is allowed as the single default allocation;
multiple personal Free accounts are rejected and cannot be rotated to multiply
individual free-tier quotas. Do not put token values in the registry or commit
them to the repository.

Example registry for two independently authorized project allocations:

```json
{
  "schema_version": 1,
  "workers": [
    {
      "worker_id": "ltx-team-1",
      "provider": "huggingface",
      "allocation_id": "approved-project-allocation-1",
      "allocation_group": "approved-video-project",
      "authorization_basis": "team_entitlement",
      "credential_env": "LTX_TEAM_TOKEN_1"
    },
    {
      "worker_id": "ltx-team-2",
      "provider": "huggingface",
      "allocation_id": "approved-project-allocation-2",
      "allocation_group": "approved-video-project",
      "authorization_basis": "team_entitlement",
      "credential_env": "LTX_TEAM_TOKEN_2"
    }
  ]
}
```

Use `enterprise_entitlement`, `paid_project_allocation`,
`provider_approved_shared_allocation`, or `self_hosted` only when that
description is factually accurate. `allocation_id` must identify a distinct
authorized capacity allocation; two tokens for the same personal quota are not
two allocations.

## Runtime behavior

1. The scheduler checks each configured allocation's quota before submitting a shot.
2. If an allocation is exhausted or has a bounded transient failure, it is marked unavailable for the current workflow attempt.
3. The same unfinished shot is tried on the next eligible allocation.
4. After a shot is normalized and its last frame is extracted, its artifact and worker provenance are checkpointed.
5. A later workflow attempt restores completed shots and rechecks quota for the configured allocations.

The production workflow still uses LTX-2.5 for actual video inference. CI tests
use fake adapters and do not submit GPU jobs. A live multi-allocation failover
test remains pending until provider-authorized allocations are configured.
