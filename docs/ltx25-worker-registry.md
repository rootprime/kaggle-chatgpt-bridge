# LTX-2.5 dual-worker registry

Production generation dispatches each missing shot through
`scripts/shot_scheduler.py`. The scheduler persists worker availability,
completed shots, and artifact provenance in
`output/shot_scheduler_state.json`. A shot is marked complete only after
normalization and final-frame extraction succeed.

## Required GitHub Actions secrets

Dual-worker production now fails closed unless all of the following secrets
are configured:

- `LTX_WORKER_REGISTRY_JSON`: the JSON registry below.
- `LTX_TEAM_TOKEN_1`: credential for worker 1.
- `LTX_TEAM_TOKEN_2`: credential for worker 2.

The registry must contain at least two independently authorized allocations.
Every worker must have its own credential environment variable, unique
allocation ID, and separately provisioned quota entitlement. The `space`
field identifies the Gradio endpoint; workers may share one Space when the
provider applies quota independently to each credential, or use separate
Space deployments when endpoint-level limits require that. A second endpoint
does not itself create quota: the independent authorized allocation does.

Example registry (replace the Space IDs and allocation identifiers with the
actual authorized resources):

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
      "credential_env": "LTX_TEAM_TOKEN_1",
      "space": "YOUR_ORG/ltx-worker-1"
    },
    {
      "worker_id": "ltx-team-2",
      "provider": "huggingface",
      "allocation_id": "approved-project-allocation-2",
      "allocation_group": "approved-video-project",
      "authorization_basis": "team_entitlement",
      "credential_env": "LTX_TEAM_TOKEN_2",
      "space": "YOUR_ORG/ltx-worker-2"
    }
  ]
}
```

Supported authorization bases are `team_entitlement`,
`enterprise_entitlement`, `paid_project_allocation`,
`provider_approved_shared_allocation`, and `self_hosted`. A single personal
Free allocation remains supported by the generic scheduler for isolated use,
but production dual-worker configuration must not rotate multiple personal
Free accounts to multiply individual quotas. Never put token values in the
registry or commit them to the repository.

## Runtime and failover

1. The scheduler checks each allocation's quota using that worker's own token.
2. If a worker is quota-exhausted during preflight or generation, it is marked
   unavailable for the current workflow attempt.
3. The same unfinished shot is retried against the next eligible worker, using
   the same previous-shot final frame as continuity input.
4. Completed shots and their provenance are preserved; they are not regenerated.
5. A later workflow attempt restores completed shots and rechecks both workers.

The quota API preflight is account-scoped, while a Gradio Space can also reject
requests due to its own run limit. A green account quota preflight does not
guarantee that the target Space will accept a generation request. If a shared
Space rejects a second independently authorized credential as well, use a
separate approved Space deployment or investigate the Space-level limit; do
not create extra personal Free accounts to bypass it.

CI tests use fake adapters and do not submit GPU jobs. A live multi-worker
failover test remains pending until the two provider-authorized allocations
and credentials are configured and both tokens can access their selected
Space endpoint(s).
