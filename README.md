# PromptPilot

An agentic model router for CS 1660/2060. A user submits a prompt with a preference (balanced, cheapest, best quality, fastest); a router agent on Amazon Bedrock looks up the available models, estimates costs, checks the user's recent prompts, and recommends a model. The user runs the prompt on it (or overrides), and everything is stored in DynamoDB.

**Status:** Phase 1 (walking skeleton) is deployed and verified. The Router currently uses rule-based recommendations; the Bedrock agent arrives in Phase 2.

Docs: [implementation plan](docs/PromptPilot-implementation-plan.md) · [Phase 1 guide](docs/PHASE1-GUIDE.md) · [project context for Claude](docs/PromptPilot-context-for-Claude.md)

## Layout

| Path | What lives there | Owner |
|---|---|---|
| `infra/` | Terraform root module (one file per area) and `catalog.json` | Ben |
| `router/` | Router Lambda (container image): handler, fallback rules, later the agent | Charlie |
| `read_api/` | Read-only Lambda for the `GET` routes | Ben |
| `frontend/` | Vite + React web app | Logan |
| `scripts/` | `phase1-smoke-test.ps1` end-to-end test | Everyone |
| `.github/workflows/` | CI and deploy workflows | Charlie |
| `docs/` | Plan, guides, and project context | Everyone |

## Working in this repo

- Work on a branch (`git switch -c yourname/topic`) and merge through a pull request. `ci` runs on every push and pull request.
- AWS: account `261806339870`, region `us-east-1`, CLI profile `promptpilot` (`$env:AWS_PROFILE = "promptpilot"`). Before any `terraform apply`, run `aws sts get-caller-identity` and check the account number.
- Run `terraform fmt -recursive` in `infra` before committing Terraform changes; CI fails on unformatted files.
- Copy code from the repo or a file, not from chat apps, which can insert invisible non-breaking spaces.
- Never commit secrets. `.tfvars`, `.env`, and `.env.local` files are git-ignored.

## Deployments

Merging to `main` deploys automatically:

| Change under | Workflow | Result |
|---|---|---|
| `router/` | deploy-router | New image in ECR, Router Lambda updated |
| `frontend/` | deploy-frontend | Site rebuilt, synced to S3, CloudFront invalidated |
| `infra/` | none | Apply by hand: `cd infra; terraform plan; terraform apply` |

## Tests

```powershell
# Router unit tests (no AWS needed)
cd router
python -m pip install -r requirements-dev.txt
python -m pytest

# End-to-end against the deployed stack (from the repo root)
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\phase1-smoke-test.ps1 -UserA "you+a@pitt.edu" -UserB "you+b@pitt.edu" -Password "Smoke-Test-2026!"
```

The smoke test should end with `15 passed, 0 failed`.

## Deploy from scratch

See `docs/PHASE1-GUIDE.md`. Order: targeted apply (ECR, deploy role) → run deploy-router once → full `terraform apply` → set GitHub variables → run deploy-frontend → smoke test.

## Teardown

Not until after the final demo. Then `cd infra; terraform destroy`. The state bucket, budget, IAM users and group, and the shared GitHub OIDC provider are not managed by Terraform; delete those by hand if you want a clean account.

## Permissions note

The GitHub Actions deploy role allows `ecr:GetAuthorizationToken` on `*` because AWS does not support scoping that action to a resource. Every other permission names specific ARNs.
