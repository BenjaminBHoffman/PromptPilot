# PromptPilot

**An agentic model router on AWS.** A user signs in, pastes a prompt, and picks what matters most: cost, quality, or speed. A router agent running on an open-weight model in Amazon Bedrock works through the decision in steps (it lists the available models, estimates the cost of this prompt on each, and checks the user's recent prompts), then recommends one model with a reason and two alternatives. The user runs the prompt on the recommendation or picks another model, and every prompt, recommendation, agent trace, and run is saved to their history.

CS 1660/2060 Final Project, University of Pittsburgh.

---

## Team

**Group name:** PromptPilot

| Name | Pitt email | Phases owned |
|---|---|---|
| Charlie Mattern | ccm115@pitt.edu | Phase 0 (setup) and Phase 1 (walking skeleton) |
| Ben Hoffman | bbh19@pitt.edu | Phase 2 (the agent) and Phase 3 (runs and history) |
| Logan Keebler | lek167@pitt.edu | Phase 4 (reliability and observability) and Phase 5 (security, docs, demo) |

### Contributions by phase

| Phase | Owner | What it delivers | Status |
|---|---|---|---|
| 0: Setup | Charlie | AWS account, IAM users and MFA, budget alert, Terraform state bucket; Bedrock access and model verification; model catalog with official prices; repository skeleton | Complete |
| 1: Walking skeleton | Charlie | All core infrastructure in Terraform; API Gateway → SQS write path; Router and read Lambdas with tests; Cognito sign-in; S3 + CloudFront site; GitHub Actions CI/CD with OIDC; end-to-end smoke test (15/15 passing) | Complete |
| 2: The agent | Ben | Bedrock Converse tool-use loop with four tools, step cap, schema validation, rule-based fallback; agent-model comparison; tests replaying recorded Bedrock responses | Planned |
| 3: Runs and history | Ben | RUN handling with ownership checks, running prompts on the chosen model, `autoRun`; agent-steps panel, run results, and history in the UI | Planned |
| 4: Reliability and observability | Logan | Stuck-job recovery, structured logs, custom metrics, CloudWatch alarms and dashboard, SNS email alerts, fault injection for the demo | Planned |
| 5: Security, docs, demo | Logan | Security checklist, final documentation, recorded demo | Planned |

---

## Architecture

```mermaid
flowchart LR
    user["User<br/>(web browser)"]

    subgraph frontend["Frontend"]
        cf["CloudFront<br/>(HTTPS, caching)"]
        site["S3 site bucket<br/>(private, OAC)"]
    end

    cognito["Amazon Cognito<br/>user pool"]

    subgraph api["API Gateway HTTP API (JWT authorizer)"]
        writes["POST /prompts<br/>POST /prompts/{id}/runs"]
        reads["GET /prompts<br/>GET /prompts/{id}<br/>GET /models<br/>GET /health"]
    end

    subgraph async["Async processing"]
        sqs["SQS job queue"]
        dlq["SQS dead-letter queue"]
        router["Router Lambda<br/>(container image)<br/>agent loop + tools"]
    end

    readfn["Read Lambda"]
    ddb[("DynamoDB<br/>single table")]
    bedrock["Amazon Bedrock<br/>agent model +<br/>5 catalog models"]

    subgraph ops["Monitoring"]
        cw["CloudWatch<br/>logs, metrics,<br/>alarms, dashboard"]
        sns["SNS<br/>email alerts"]
    end

    subgraph cicd["CI/CD"]
        gha["GitHub Actions<br/>(OIDC deploy role)"]
        ecr["Amazon ECR<br/>Router image"]
    end

    user -->|load app| cf --> site
    user -->|sign in| cognito
    user -->|JWT| writes
    user -->|JWT| reads
    writes -->|SendMessage<br/>userSub from token| sqs
    sqs --> router
    sqs -. "after 3 failed attempts" .-> dlq
    router -->|prompts, runs, traces| ddb
    router -->|Converse API| bedrock
    reads --> readfn --> ddb
    gha -->|push image| ecr -->|image| router
    gha -->|sync site| site
    router -. logs and metrics .-> cw
    dlq -. alarm .-> cw
    cw --> sns
```

### Components

| Component | Role in the system |
|---|---|
| **CloudFront + S3** | Serves the React web app over HTTPS. The S3 bucket is private; only CloudFront can read it, through Origin Access Control. |
| **Amazon Cognito** | Handles sign-up (with email verification), sign-in, and short-lived JWTs. A user's Cognito `sub` is the key for all of their data. |
| **API Gateway (HTTP API)** | The public API. A JWT authorizer rejects missing or invalid tokens before anything else runs. The two `POST` routes send messages **directly to SQS** with no Lambda in between, attaching the caller's `sub` from the verified token as a message attribute. The `GET` routes call the read Lambda. All routes are throttled. |
| **SQS job queue + DLQ** | Decouples requests from processing, so an agent loop can take longer than API Gateway's 30-second limit. Each job is retried up to 3 times, then moved to the dead-letter queue. |
| **Router Lambda** | A container image from ECR. For a ROUTE job it validates the input, creates the prompt item, runs the agent loop on Bedrock, and saves the recommendation and trace. For a RUN job it checks that the caller owns the prompt, calls the chosen model, and saves the response, tokens, latency, and cost. It trusts the user ID only from the message attribute, never the message body. |
| **Agent loop** | Our own loop inside the Router (not a managed agent service): the agent model calls `get_candidate_models`, `estimate_cost`, and `get_recent_prompts`, then `submit_recommendation`. It runs at most 6 steps, every answer is validated against the catalog, and a rule-based fallback guarantees a recommendation. |
| **Read Lambda** | Serves history, single prompts with their runs, the model catalog, and a health check. It returns 404 for anything outside the caller's own data. |
| **DynamoDB** | One on-demand table with generic `PK`/`SK` keys: prompts under `USER#<sub>`, runs under `PROMPT#<id>`, and the model catalog under `CATALOG`. Conditional writes make duplicate deliveries harmless. |
| **Amazon Bedrock** | Hosts the open-weight agent model (Qwen3 Next 80B by default) and the five catalog models (Nemotron Nano 9B, Qwen3 Next 80B, Qwen3 Coder Next, gpt-oss-120b, DeepSeek V3.2). No GPUs to manage; pay per token. |
| **Amazon ECR** | Stores the Router container images, built and pushed by GitHub Actions. |
| **CloudWatch + SNS** | Structured JSON logs (never prompt text), built-in and custom metrics, alarms (for example, any message in the DLQ), and a dashboard. Alarms email the team through SNS. |
| **GitHub Actions** | Runs tests on every push and pull request. Merges to `main` deploy the Router and the frontend automatically, authenticating to AWS with OIDC, so no AWS keys are stored in GitHub. |

### How requests flow

**Submitting a prompt**

1. The browser loads the app from CloudFront and signs in with Cognito, receiving a JWT.
2. The user submits a prompt. The browser generates a time-ordered ID (a ULID) and sends `POST /prompts` with the JWT.
3. API Gateway verifies the token and puts the request on the SQS queue, with the caller's `sub` attached as a message attribute.
4. SQS delivers the job to the Router Lambda, which validates it and creates the prompt item in DynamoDB.
5. The Router runs the agent loop on Bedrock, then saves the recommendation and the agent's steps.
6. The browser polls `GET /prompts/{id}` through the read Lambda and shows the recommendation and agent steps.

**Running a prompt**

1. The user clicks Run (or picks another model), sending `POST /prompts/{id}/runs`.
2. API Gateway queues a RUN job, again with the caller's `sub` from the token.
3. The Router confirms the caller owns the prompt, calls the chosen model through Bedrock, and saves the response, token counts, latency, and cost.
4. The browser polls and shows the result.

**Failures:** if processing throws an error, SQS retries the job. After 3 failed attempts the job moves to the DLQ, the prompt is shown as FAILED, and a CloudWatch alarm emails the team through SNS. Invalid input is marked FAILED immediately and never retried.

**Deploying:** merging to `main` runs GitHub Actions, which assumes a narrowly scoped AWS role through OIDC. Router changes build a new image, push it to ECR, and update the Lambda. Frontend changes rebuild the site, sync it to S3, and invalidate CloudFront. Infrastructure changes are reviewed and applied by hand with Terraform.

---

## Repositories

All project code and infrastructure as code live in one repository:

**https://github.com/BenjaminBHoffman/PromptPilot**

| Folder | Contents |
|---|---|
| [`infra/`](https://github.com/BenjaminBHoffman/PromptPilot/tree/main/infra) | Terraform (IaC) for every AWS resource, plus `catalog.json`, the model catalog |
| [`router/`](https://github.com/BenjaminBHoffman/PromptPilot/tree/main/router) | Router Lambda: handler, agent loop, tools, fallback rules, tests, Dockerfile |
| [`read_api/`](https://github.com/BenjaminBHoffman/PromptPilot/tree/main/read_api) | Read-only Lambda for the `GET` routes |
| [`frontend/`](https://github.com/BenjaminBHoffman/PromptPilot/tree/main/frontend) | Vite + React web app |
| [`.github/workflows/`](https://github.com/BenjaminBHoffman/PromptPilot/tree/main/.github/workflows) | CI, Router deploy, and frontend deploy workflows |
| [`scripts/`](https://github.com/BenjaminBHoffman/PromptPilot/tree/main/scripts) | End-to-end smoke test |
| [`docs/`](https://github.com/BenjaminBHoffman/PromptPilot/tree/main/docs) | Implementation plan, Phase 1 guide, project context |

Terraform state is stored remotely in a versioned, private S3 bucket with native state locking; it is not part of the repository.

---

## Developer guide: build, deploy, and test

Everything below is for working on the project: setting up your machine, deploying the stack (to our account or a fresh one), running locally, and testing. Follow it top to bottom on a fresh clone.

**Status:** Phase 1 (walking skeleton) is deployed and verified. The Router currently uses rule-based recommendations; the Bedrock agent arrives in Phase 2.

More detail: [implementation plan](docs/PromptPilot-implementation-plan.md) · [Phase 1 guide](docs/PHASE1-GUIDE.md) · [project context for Claude](docs/PromptPilot-context-for-Claude.md)

### Layout

| Path | What lives there | Built in |
|---|---|---|
| `infra/` | Terraform root module (one file per area) and `catalog.json` | Phase 1 (monitoring in Phase 4) |
| `router/` | Router Lambda (container image): handler, fallback rules, agent loop, tools, tests | Phases 1–3 |
| `read_api/` | Read-only Lambda for the `GET` routes | Phases 1 and 3 |
| `frontend/` | Vite + React web app | Phases 1 and 3 |
| `scripts/` | `phase1-smoke-test.ps1` end-to-end test | Phase 1 |
| `.github/workflows/` | CI and deploy workflows | Phase 1 |
| `docs/` | Plan, guides, and project context | All phases |

### Prerequisites

| Tool | Version | Install (Windows) |
|---|---|---|
| Git | any recent | `winget install Git.Git` |
| AWS CLI | v2 | `winget install Amazon.AWSCLI` |
| Terraform | 1.10 or newer | `winget install Hashicorp.Terraform` |
| Python | 3.12 | `winget install Python.Python.3.12` |
| Node.js | 20 or newer | `winget install OpenJS.NodeJS.LTS` |
| Docker Desktop | optional, only to build the Router image locally | `winget install Docker.DockerDesktop` |

You also need your own IAM user in the `promptpilot-devs` group. Configure it once:

```powershell
aws configure --profile promptpilot      # your access key and secret, then: us-east-1, json
$env:AWS_PROFILE = "promptpilot"         # every new PowerShell window
aws sts get-caller-identity              # Account must be 261806339870
```

### Working in this repo

- Work on a branch (`git switch -c yourname/topic`) and merge through a pull request. `ci` runs on every push and pull request.
- AWS: account `261806339870`, region `us-east-1`, CLI profile `promptpilot`. Before any `terraform apply`, run `aws sts get-caller-identity` and check the account number.
- Run `terraform fmt -recursive` in `infra` before committing Terraform changes; CI fails on unformatted files.
- Copy code from the repo or a file, not from chat apps, which can insert invisible non-breaking spaces.
- On Windows, pass JSON to the AWS CLI through files (`file://name.json`), created with `Set-Content -Encoding ascii`; PowerShell mangles inline JSON.
- Never commit secrets. `.tfvars`, `.env`, and `.env.local` files are git-ignored.

### Deployments

Merging to `main` deploys automatically:

| Change under | Workflow | Result |
|---|---|---|
| `router/` | deploy-router | New image in ECR, Router Lambda updated |
| `frontend/` | deploy-frontend | Site rebuilt, synced to S3, CloudFront invalidated |
| `infra/` | none | Apply by hand: `cd infra; terraform plan; terraform apply` |

### Deploy from scratch

Use this to rebuild after a `terraform destroy`, or to stand the project up in a different AWS account. The order matters: the Router Lambda can't be created until its image exists in ECR, and the image can't be pushed until the deploy role exists.

**1. One-time account setup** (skip in our account; already done)

```powershell
$acct = aws sts get-caller-identity --query Account --output text

# Terraform state bucket (must exist before terraform init)
aws s3api create-bucket --bucket "promptpilot-tfstate-$acct" --region us-east-1
aws s3api put-bucket-versioning --bucket "promptpilot-tfstate-$acct" --versioning-configuration Status=Enabled
aws s3api put-public-access-block --bucket "promptpilot-tfstate-$acct" --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

# GitHub OIDC provider (ci.tf looks it up; create it only if the account has none)
aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com --client-id-list sts.amazonaws.com --thumbprint-list 6938fd4d98bab03faadb97b34396831e3780aea1
```

Then, for a different account or repository, update two values:

- `infra/backend.tf`: the state bucket name.
- `infra/variables.tf`: `github_repo`, in the subject format GitHub sends, `owner@ownerId/name@repoId` (ours is `BenjaminBHoffman@146292726/PromptPilot@1478295272`). To find it, temporarily add a workflow step that prints the OIDC token's `sub` claim; `docs/PHASE1-GUIDE.md` has one.

**2. Create ECR and the deploy role**

```powershell
cd infra
terraform init
terraform apply -target="aws_ecr_lifecycle_policy.router" -target="aws_iam_role_policy.github_deploy"
terraform output -raw github_deploy_role_arn
```

This also creates the site bucket and CloudFront (5–15 minutes).

**3. Set GitHub repository variables, part 1**

On GitHub: **Settings → Secrets and variables → Actions → Variables** tab (not Secrets). Add `AWS_DEPLOY_ROLE_ARN` with the ARN from step 2.

**4. Push the first Router image**

**Actions → deploy-router → Run workflow** on `main`. It pushes the image as both the commit SHA and `latest`; the "Update Lambda" step skips on this first run. Confirm:

```powershell
aws ecr describe-images --repository-name promptpilot-router --query "imageDetails[].imageTags"
```

**5. Create everything else**

```powershell
terraform apply
terraform output
```

**6. Set GitHub repository variables, part 2**

Add these from `terraform output`: `API_URL` (without the trailing `/`), `COGNITO_USER_POOL_ID`, `COGNITO_CLIENT_ID`, `SITE_BUCKET`, `CLOUDFRONT_DISTRIBUTION_ID`.

**7. Deploy the frontend**

**Actions → deploy-frontend → Run workflow** on `main`, then open `https://<cloudfront_domain>` (`terraform output -raw cloudfront_domain`).

**8. Verify** with the smoke test (see Tests below). It should end with `15 passed, 0 failed`.

### Run the frontend locally

From `frontend/` (see `frontend/README.md` for first-time setup):

```powershell
npm ci
Push-Location ..\infra
$apiUrl = (terraform output -raw api_url).TrimEnd('/')
$poolId = terraform output -raw cognito_user_pool_id
$clientId = terraform output -raw cognito_client_id
Pop-Location
@"
VITE_API_URL=$apiUrl
VITE_USER_POOL_ID=$poolId
VITE_USER_POOL_CLIENT_ID=$clientId
"@ | Set-Content -Path .env.local -Encoding ascii
npm run dev
```

Open http://localhost:5173. It talks to the deployed API, so the stack must be up.

### Tests

```powershell
# Router unit tests (no AWS needed)
cd router
python -m pip install -r requirements-dev.txt
python -m pytest

# End-to-end against the deployed stack (from the repo root)
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\phase1-smoke-test.ps1 -UserA "you+a@pitt.edu" -UserB "you+b@pitt.edu" -Password "Smoke-Test-2026!"
```

The smoke test creates and confirms its two test users, then checks authentication, the happy path, user isolation, a spoofed `userSub`, invalid input, duplicate delivery, and history order. It should end with `15 passed, 0 failed`. The password must have 8+ characters with upper, lower, number, and symbol, and no commas.

### Troubleshooting

| Error | Fix |
|---|---|
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` in a deploy workflow | `github_repo` doesn't match GitHub's subject (with numeric IDs), or the run wasn't on `main` |
| `Source image ... :latest does not exist` on `terraform apply` | Run deploy-router (step 4) before the full apply |
| `image manifest ... media type ... is not supported` | The image was built with attestations; `deploy-router.yml` already builds with `--provenance=false --sbom=false` |
| `Invalid bucket name ""` in deploy-frontend | A repository variable is missing or was added as a secret |
| `EntityAlreadyExists` for the OIDC provider | The account already has one; `ci.tf` looks it up, so delete any `aws_iam_openid_connect_provider` resource you added |
| Terraform `Invalid character` on every line | Non-breaking spaces from a chat app; rewrite the file from the repo |
| `https://cognito-idp.<cognito... is not a valid URL` locally | `frontend/.env.local` has placeholders; regenerate it and restart `npm run dev` |
| Smoke test: `Output "api_url" not found` | The full `terraform apply` hasn't run yet |

### Teardown

Not until after the final demo. Then `cd infra; terraform destroy`. The state bucket, budget, IAM users and group, and the shared GitHub OIDC provider are not managed by Terraform; delete those by hand if you want a clean account.

### Permissions note

The GitHub Actions deploy role allows `ecr:GetAuthorizationToken` on `*` because AWS does not support scoping that action to a resource. Every other permission names specific ARNs.
