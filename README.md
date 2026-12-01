# PromptPilot

An agentic model router for CS 1660/2060. A user submits a prompt with a preference (balanced, cheapest, best quality, fastest); a router agent on Amazon Bedrock looks up the available models, estimates costs, checks the user's recent prompts, and recommends a model. The user runs the prompt on it (or overrides), and everything is stored in DynamoDB.

Full plan: [`docs/PromptPilot-implementation-plan.md`](docs/PromptPilot-implementation-plan.md). Project context for Claude: [`docs/PromptPilot-context-for-Claude.md`](docs/PromptPilot-context-for-Claude.md).

## Layout

| Path | What lives there | Owner |
|---|---|---|
| `infra/` | Terraform root module (one file per area) and `catalog.json` | Ben |
| `router/` | Router Lambda (container image): agent loop, tools, fallback | Charlie |
| `read_api/` | Read-only Lambda for the `GET` routes | Ben |
| `frontend/` | Vite + React web app | Logan |
| `.github/workflows/` | CI and deploy workflows | Charlie |
| `docs/` | Implementation plan and project context | Everyone |

## Working in this repo

- Work on a branch (`git switch -c yourname/topic`) and merge through a pull request. `ci.yml` runs on every pull request.
- AWS: account `261806339870`, region `us-east-1`, CLI profile `promptpilot`. Before any `terraform apply`, run `aws sts get-caller-identity` and check the account number.
- Never commit secrets. `.tfvars` and `.env` files are git-ignored.

## Run the tests

```powershell
cd router
python -m pip install -r requirements-dev.txt
python -m pytest
```

## Deploy from a fresh clone

1. `cd infra; terraform init`
2. `terraform apply -target=aws_ecr_repository.router` (the Router Lambda needs an image first)
3. Run the **deploy-router** workflow once
4. `terraform apply`
5. Run the **deploy-frontend** workflow
6. Confirm the SNS subscription emails

Teardown: `terraform destroy`.

## Permissions note

The GitHub Actions deploy role allows `ecr:GetAuthorizationToken` on `*` because AWS does not support scoping that action to a resource. Every other permission names specific ARNs.
