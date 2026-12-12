# Dual LTX-2.5 worker configuration

Production generation now requires a registry with **at least two independently
authorized allocations**. The workflow fails before inference if the registry is
missing, a credential is missing, or two workers point at the same Space.

## GitHub Actions secrets

Configure these repository or environment secrets:

- `LTX_WORKER_REGISTRY_JSON`: JSON registry shown below.
- `LTX_TEAM_TOKEN_1`: credential for worker 1.
- `LTX_TEAM_TOKEN_2`: credential for worker 2.

The two Hugging Face Space endpoints must be separately deployed/authorized
LTX-2.5 workers, not merely two tokens pointed at the same Space. Use the
actual Space IDs you control or are authorized to use. Each allocation must
have its own independently provisioned quota entitlement.

Example registry (replace the Space IDs and allocation identifiers with the
real approved resources):

```json
{
  "schema_version": 1,
  "workers": [
    {
      "worker_id": "ltx-team-worker-1",
      "provider": "huggingface",
      "allocation_id": "approved-allocation-001",
      "allocation_group": "approved-team-project",
      "authorization_basis": "team_entitlement",
      "credential_env": "LTX_TEAM_TOKEN_1",
      "space": "YOUR_ORG/ltx-worker-1"
    },
    {
      "worker_id": "ltx-team-worker-2",
      "provider": "huggingface",
      "allocation_id": "approved-allocation-002",
      "allocation_group": "approved-team-project",
      "authorization_basis": "team_entitlement",
      "credential_env": "LTX_TEAM_TOKEN_2",
      "space": "YOUR_ORG/ltx-worker-2"
    }
  ]
}
```

Supported authorization bases are `team_entitlement`,
`enterprise_entitlement`, `paid_project_allocation`,
`provider_approved_shared_allocation`, and `self_hosted`. The registry
continues to reject multiple personal Free-account allocations. Never put
tokens directly in this JSON; it contains environment variable names only.

## Failover behaviour

For each unfinished shot, the scheduler checks each available allocation's
quota with that worker's credential, then submits to that worker's configured
Space. A quota rejection during preflight or generation marks that worker
unavailable for the current workflow attempt and retries the **same shot**
against the next eligible worker. The prior completed shot's final frame is
passed unchanged as the continuity input. Completed shots are not regenerated.

A new workflow attempt rechecks quota. It does not inherit temporary worker
exclusions from the prior attempt. If both workers are unavailable, the
workflow preserves its checkpoint and stops in `WAITING_FOR_ELIGIBLE_WORKER`.

## Important distinction

The quota API preflight is account-scoped, while a Gradio Space can also reject
requests due to its own run limit. Therefore each worker must have a distinct
Space endpoint as well as a distinct authorized credential/allocation. A green
account quota preflight is not proof that the target Space will accept a run.
