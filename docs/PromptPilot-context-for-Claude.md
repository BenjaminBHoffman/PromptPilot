# PromptPilot: Project Context for Claude

> **How to use this file:** paste the whole thing into a new Claude conversation, then fill in the line below and ask your question. For best results, also attach `PromptPilot-implementation-plan.md` and `catalog.json` from the team.
>
> **I am:** `[Logan / Ben]` — and I'm working on: `[e.g., Step 1.4, the API Gateway → SQS integration]`

---

## Instructions for Claude

You are helping a member of a three-person student team build **PromptPilot**, the final project for CS 1660/2060 (cloud computing) at the University of Pittsburgh. Everything you need is in this file.

- **Build to the design below.** The proposal is already submitted and won't be revised; the two approved changes are listed under "Decisions."
- **Our machines are Windows with PowerShell.** Give PowerShell commands, and follow the Windows rules under "Gotchas we already hit."
- **Never ask for or accept secrets** (access keys, passwords). If I paste one by accident, tell me to rotate it.
- **Respect ownership.** If my question touches a teammate's area, help me, but point out who owns it so we coordinate.
- **Prefer the smallest step that works end to end,** in the phase order below.

---

## What PromptPilot is

A web app where an **AI agent picks the right model for a prompt**. A user signs in, pastes a prompt, and picks a preference (balanced, cheapest, best quality, fastest). A router agent running on an open-weight model in **Amazon Bedrock** works through the decision in steps using tools (list models, estimate cost, check the user's recent prompts), then recommends one model with a reason and two alternatives. The user runs the prompt on the recommendation or overrides it and sees the response, tokens, latency, and cost. Everything is stored in DynamoDB as the user's history, and the UI shows the agent's steps.

**Scope (MVP):** Bedrock models only. No self-hosted models, no user-supplied API keys, no multi-turn chat, no streaming, text only, single region (us-east-1).

## Team and ownership

| Person | AWS username | Owns |
|---|---|---|
| Logan Keebler | `logan` | Frontend, Cognito auth, monitoring and alarms, demo video |
| Ben Hoffman | `ben` | API Gateway, read Lambda, DynamoDB data model, Terraform |
| Charlie Mattern | `charlie` | Router agent (Bedrock, tools, agent loop), CI/CD; set up the AWS account |

By phase (as in the README): Charlie built Phases 0–1, Ben Phases 2–3, and Logan Phases 4–5, including the Phase 4 changes to the Router.

Repository: `https://github.com/BenjaminBHoffman/PromptPilot` (the deploy role trusts only this exact name on `main`)

## Decisions

1. **Agent flow:** the agent recommends and the user runs. `POST /prompts` also accepts an optional `autoRun: true` that makes the Router run the recommended model right away.
2. **Reviewer change:** both `POST` routes go **directly from API Gateway to SQS** (no Lambda). A small **read-only Lambda** serves the `GET` routes. The Router Lambda therefore does input validation, creates the prompt item, and checks ownership before any run.
3. **Proposal stays as submitted.** We build to it with the two changes above.

---

## AWS account facts (no secrets)

| Item | Value |
|---|---|
| Account ID | `261806339870` |
| Region | `us-east-1`, always |
| Console sign-in | `https://261806339870.signin.aws.amazon.com/console` |
| IAM users | `charlie`, `logan`, `ben`, all in group `promptpilot-devs` (AdministratorAccess) |
| CLI profile name | `promptpilot` |
| Terraform state bucket | `promptpilot-tfstate-261806339870` (versioned, Block Public Access on) |
| Budget | `promptpilot-monthly`, $20/month, emails all three at 80% actual and 100% forecast |

Terraform backend:

```hcl
terraform {
  backend "s3" {
    bucket       = "promptpilot-tfstate-261806339870"
    key          = "promptpilot/terraform.tfstate"
    region       = "us-east-1"
    use_lockfile = true
  }
}
```

**Before any `terraform apply`:** run `aws sts get-caller-identity` and confirm `Account` is `261806339870` and the `Arn` ends in your own username.

## Models (verified by real calls in our account)

Bedrock no longer needs manual model enablement; models enable on first call. All of these work with their **plain model ID** (no inference profiles), so IAM uses ARNs like `arn:aws:bedrock:us-east-1::foundation-model/<model-id>`.

**Catalog (run targets)**, prices per 1M tokens, us-east-1 standard tier:

| Role | Model ID | Input | Output |
|---|---|---|---|
| Cheapest | `nvidia.nemotron-nano-9b-v2` | $0.06 | $0.23 |
| Fast, balanced | `qwen.qwen3-next-80b-a3b` | $0.15 | $1.20 |
| Coding | `qwen.qwen3-coder-next` | $0.50 | $1.20 |
| Reasoning | `openai.gpt-oss-120b-1:0` | $0.15 | $0.60 |
| Best quality | `deepseek.v3.2` | $0.62 | $1.85 |

Prices are confirmed on the official Bedrock pricing page. Context windows are set to a safe 128,000 for all models in `catalog.json` (exact for gpt-oss-120b). Quotas are 100,000,000 tokens per minute on demand for every model we use, so throttling isn't a concern. Backup cheap model: `openai.gpt-oss-20b-1:0` ($0.07 / $0.30).

**Model behavior notes:**

- Nemotron Nano 9B is a reasoning model: it writes its thinking, ends it with `</think>`, then answers. Sending `/no_think` as the system prompt turns that off (tested). The Router always sends `/no_think` to Nemotron and, for every model, keeps only the text after `</think>` if one appears (gpt-oss and DeepSeek can also return reasoning).
- gpt-oss-120b returns at most 16,384 tokens per response; never set `maxTokens` above that for it.

**Agent model:** `openai.gpt-oss-120b-1:0`, picked by the 20-prompt comparison in Phase 2 (results in `docs/agent-model-eval.txt`): 0/20 fallbacks, about 3 steps and 3 seconds, about $0.0007 per recommendation. The other candidates were `qwen.qwen3-next-80b-a3b` (the old default; 7/20 fallbacks) and `moonshotai.kimi-k2.5` (0/20 fallbacks at about 3× the cost; $0.60 / $3.00, not in catalog, so it needs its own IAM ARN if chosen). All three passed a single-tool Converse test (`stopReason: tool_use`).

**Not usable:** `meta.llama3-3-70b-instruct` (marked Legacy) and the proprietary `openai.gpt-6-*` models (require an AWS Sales agreement). Models can go legacy at any time; the catalog is data, so a swap is a one-line change.

---

## Architecture

```
Browser ──HTTPS──> CloudFront ──OAC──> S3 site bucket (React app)
   │
   ├─ sign in ──> Cognito (JWT)
   │
   ├─ POST /prompts, POST /prompts/{id}/runs ──> API Gateway (HTTP API, JWT authorizer)
   │                                              └─ SQS-SendMessage integration ──> SQS job queue ──> DLQ (after 3)
   │                                                                                    │
   │                                                                                    v
   │                                                     Router Lambda (container from ECR)
   │                                                     ├─ agent loop ──> Bedrock Converse + tools
   │                                                     └─ read/write ──> DynamoDB
   │
   └─ GET /prompts, /prompts/{id}, /models ──> API Gateway ──> read-only Lambda ──> DynamoDB

CloudWatch (logs, EMF metrics, alarms, dashboard) ──> SNS (email)
GitHub Actions (OIDC) ──> ECR image + Lambda update; S3 sync + CloudFront invalidation
```

**11 AWS services:** S3, CloudFront, API Gateway, Lambda, ECR, SQS (+DLQ), DynamoDB, Cognito, Bedrock, CloudWatch, SNS.

### Write path (API Gateway → SQS)

- `POST /prompts` integration: `integration_subtype = "SQS-SendMessage"`, `MessageBody = $request.body`, message attributes `type = ROUTE` and `userSub = ${context.authorizer.claims.sub}` (in Terraform, escape as `$${...}`). API Gateway uses an IAM role allowed only `sqs:SendMessage` on the job queue.
- `POST /prompts/{id}/runs`: same, with `type = RUN` and `promptId` from `${request.path.id}`.
- **Verify the claim mapping first** by sending a test request and inspecting the message in the SQS console. Fallbacks if it won't interpolate: REST API with a VTL template, or a tiny Lambda for writes.
- The browser generates the prompt ID as a **ULID** and sends `{promptId, text, preference, autoRun}`. HTTP APIs can't reshape the response, so the browser gets SQS's reply, not a custom body.
- For a few seconds before the Router writes the item, `GET /prompts/{id}` returns 404. The UI shows that as "Queued."
- Bad input becomes a `FAILED` prompt (async), not an instant 400.

### Router Lambda rules

- Read `userSub` **only from message attributes**, never the body.
- ROUTE: validate (ULID, text 1–32,000 chars, known preference) → `PutItem` with `attribute_not_exists(SK)` (duplicate deliveries stop here) → run the agent → write recommendation, trace, `RECOMMENDED`.
- RUN: **ownership check** (`GetItem USER#<sub>/PROMPT#<id>`; if missing, discard) → prompt must be `RECOMMENDED` → create run item → call the model via Converse (`/no_think` system prompt for Nemotron; strip anything before `</think>`) → write response, tokens, latency, cost, `DONE` or `FAILED`.
- Validation errors fail immediately (delete the message). Throttling and 5xx are retried by SQS.
- SQS: batch size 1, `ReportBatchItemFailures`, visibility timeout 30 min (6× the 5-min function timeout), `maxReceiveCount = 3`.
- **Retries (Phase 4):** when a job raises, the Router calls `ChangeMessageVisibility` so SQS retries it after 10 s, then 20 s, not 30 minutes. A retry takes over an item left in `ROUTING` or `RUNNING`: allowed on a redelivery, or once its `updatedAt` is older than 5 minutes, and conditional on the `updatedAt` it read, so only one retry wins. The third failure marks the prompt or run `FAILED`; the message moves to the DLQ on its next receive.
- An `autoRun` run uses the prompt's ULID as its run ID, so a retry can find and finish it.

### Agent design

Our own loop inside the Router (not Bedrock Agents). Max 6 steps, token cap per call, temperature about 0.2.

| Tool | Does |
|---|---|
| `get_candidate_models()` | Returns the catalog from DynamoDB (cached 5 min) |
| `estimate_cost(model_ids)` | Plain code: counts prompt tokens, assumes an output length by prompt type, returns cost and speed per model |
| `get_recent_prompts(limit)` | Last few prompts' categories and chosen models; **the Router supplies `userSub`, not the model** |
| `submit_recommendation(model_id, reason, alternatives[2], category)` | Ends the loop; validated against a JSON schema and the catalog; one retry on error |

Fallback: a rule table (preference × prompt length/type → default model) if the agent hits the step cap or fails validation twice. The item records `usedFallback`. Tests replay recorded Bedrock responses so CI never spends tokens.

### Data model (one DynamoDB table, `promptpilot`, on-demand, keys `PK`/`SK`, no GSIs)

| Item | PK | SK | Main attributes |
|---|---|---|---|
| Prompt | `USER#<sub>` | `PROMPT#<ulid>` | text, preference, status, category, recommendation, agentTrace, usedFallback, createdAt, updatedAt |
| Run | `PROMPT#<ulid>` | `RUN#<ulid>` | ownerSub, modelId, status, response, inputTokens, outputTokens, latencyMs, costUsd, error |
| Model | `CATALOG` | `MODEL#<id>` | displayName, bedrockModelId, parameters, contextWindow, priceInPer1M, priceOutPer1M, speedTier, strengths |

Statuses: prompt `ROUTING → RECOMMENDED / FAILED`; run `RUNNING → DONE / FAILED`. All transitions use conditional updates.

### API

| Method | Path | Handled by |
|---|---|---|
| POST | `/prompts` | API Gateway → SQS |
| POST | `/prompts/{id}/runs` | API Gateway → SQS |
| GET | `/prompts` | read Lambda (Query `USER#<sub>`, newest first, limit 20) |
| GET | `/prompts/{id}` | read Lambda (GetItem, then Query runs) |
| GET | `/models` | read Lambda (Query `CATALOG`) |
| GET | `/health` | read Lambda, no auth |

The read Lambda takes `sub` only from `event.requestContext.authorizer.jwt.claims.sub` and returns 404 for anything not under the caller's partition. Throttle all routes (about 5 req/s, burst 10).

### IAM (specific ARNs only)

- **API Gateway role:** `sqs:SendMessage` on the job queue.
- **Read Lambda:** `dynamodb:GetItem`, `dynamodb:Query` on the table.
- **Router Lambda:** SQS receive/delete/change-visibility/get-attributes on the job queue; DynamoDB `GetItem`, `PutItem`, `UpdateItem`, `Query`; `bedrock:InvokeModel` on the catalog models plus the agent model (build the list from `catalog.json` in Terraform).
- **GitHub deploy role (OIDC, `main` branch only):** ECR push on the router repo (`ecr:GetAuthorizationToken` needs `*`, explained in README); `lambda:UpdateFunctionCode`/`GetFunction` on the Router; S3 put/delete/list on the site bucket; `cloudfront:CreateInvalidation` on our distribution.
- No secrets anywhere: OIDC for CI, roles for Lambdas, no third-party APIs. Never log prompt text or responses.

### Observability (built in Phase 4)

- **Logs:** one JSON line per event (`received`, `agent_step`, `recommended`, `attempt_failed`, `gave_up`, `reclaimed`, `run_done`, ...) with `promptId`, `runId`, `step`, `tool`, `ms`, `ok`, and `attempt` where they apply; never prompt text, responses, or the Cognito sub. 14-day retention. Saved Logs Insights query: `promptpilot/prompt-timeline`.
- **Custom metrics** (EMF from `router/app/metrics.py`; namespace `PromptPilot`, dimension `Service=router`): `AgentSteps`; `FallbackUsed` (0 or 1, so its Average is the fallback rate); `JobFailures` (caught failures, which Lambda's `Errors` metric never sees because the handler reports them as batch item failures).
- **Alarms** (`infra/monitoring.tf`) to SNS email: DLQ ≥ 1; Router errors > 3 in 5 min (`JobFailures` plus Lambda `Errors`); oldest message > 5 min; API 5xx > 5%; fallback > 30% in an hour. One dashboard.
- **Fault injection** (`FAULT_INJECT`, dev only, default `off`, set with `terraform apply -var="fault_inject=..."`): `throw` fails every new prompt after saving it (retries, FAILED, DLQ, alarms, in about a minute); `bad_model` replaces the agent's submitted model with a fake one (two invalid submissions, then the fallback).

---

## Repo layout

```
PromptPilot/        (repo root; .gitignore, .gitattributes committed)
├── docs/           plan, phase guides, security checklist, demo script, this context file
├── infra/          backend.tf providers.tf variables.tf outputs.tf frontend.tf auth.tf
│                   api.tf routing.tf data.tf iam.tf monitoring.tf ci.tf catalog.tf catalog.json
│                   terraform.tfvars.example (copy to the git-ignored terraform.tfvars)
├── router/         Dockerfile, app/{handler,agent,tools,fallback,metrics}.py, tests/ (+ fixtures/)
├── read_api/       handler.py, tests/
├── frontend/       Vite + React (Amplify Auth for Cognito)
└── .github/workflows/  ci.yml, deploy-router.yml, deploy-frontend.yml
```

---

## Status (as of 2026-12-03)

**Done:** proposal submitted; AWS account, IAM users, group, budget (with Ben's new email), and state bucket created; MFA on for root and `charlie`; Ben signed in; Bedrock access, all models, quotas, and prices verified; Nemotron `/no_think` tested; test fixtures, `catalog.json`, `.gitignore`, `.gitattributes`, and docs committed.

**Open in Phase 0:**

- [ ] Logan: finish AWS setup (below).
- Repo skeleton and the Phase 1 starter are merged.

**Phase 1 deployed and verified:** the whole stack is applied with Terraform, the Router deploys through GitHub Actions, the smoke test passes 15/15, and the frontend is live on CloudFront and works end to end. Merges to `main` that touch `router/` or `frontend/` deploy automatically. Remaining Phase 1 checks: the two-user browser walkthrough and confirming `POST /prompts` without a valid token returns 401.

**Phase 2 done (Ben):** `tools.py` has the four tools, `agent.py` runs the Converse loop (6 steps, one retry on an invalid submission, a nudge when the model replies in plain text, then the rule-based fallback), and `fallback.py` follows the plan's rule table. Live prompts get agent recommendations with a trace and `usedFallback: false`. The agent model is now `openai.gpt-oss-120b-1:0` (see "Agent model" above). CI replays a recorded gpt-oss-120b run (`router/tests/fixtures/agent-normal-run.json`, made with `scripts/record_agent_fixture.py`) in `router/tests/test_agent.py`; 18 tests pass.

**Phase 3 (Ben):**

- **Step 3.1, deployed and verified live:** RUN messages (ownership check, ready check, run item, Converse call, then response, tokens, latency, and cost) and `autoRun`. The RUN body is `{"runId": "<ULID>", "modelId": "<optional catalog id>"}`; without `modelId`, the recommended model runs.
- **Step 3.2, written:** recommendation card (using `estimatedCostUsd`, which the Router now stores on each recommendation), agent steps panel, run buttons and results, and paged history. Still to check on the live site: Phase 3's "Done when" (submit, see the steps, run on the recommendation and on an override, then find it all in history after signing out and back in).

**Phase 4 written (Logan):** retries after 10 s and 20 s, stuck-job takeover, FAILED after the third attempt, `autoRun` run IDs, JSON step logs, EMF metrics, `infra/monitoring.tf` (SNS, five alarms, dashboard, saved query), and both fault modes. The Router changes are in `handler.py` (plus the new `metrics.py`) and `agent.py`; `docs/PHASE4-5-GUIDE.md` lists every change, the deploy steps, and how to trigger each alarm.

**Phase 5 written (Logan):** security checklist with the evidence for each item (`docs/SECURITY-CHECKLIST.md`); new tests for RUN ownership, read-API isolation, prompt injection, and log hygiene (52 Router tests and 17 read-API tests, both run by CI); the read API returns 400, not 500, for a malformed `nextToken`; the smoke test's two old-rule checks accept any catalog model; README updated; demo script with corrected goal labels (`docs/DEMO-SCRIPT.md`).

**Fixed gaps:** prompts stuck in `ROUTING` and runs stuck in `RUNNING`, the missing RUN ownership tests, and the stale smoke-test checks.

**Next:** deploy and verify Phases 4–5 with `docs/PHASE4-5-GUIDE.md` (it includes the two leftover Phase 1 checks), then record the demo with `docs/DEMO-SCRIPT.md`.

**Deployed values:** run `terraform output` in `infra` (API URL, CloudFront domain, Cognito IDs, site bucket, distribution ID, deploy role ARN, queue URL). The GitHub repository has these as Actions *variables*: `AWS_DEPLOY_ROLE_ARN`, `API_URL`, `COGNITO_USER_POOL_ID`, `COGNITO_CLIENT_ID`, `SITE_BUCKET`, `CLOUDFRONT_DISTRIBUTION_ID`.

## Phases and who does what

| Week | Logan | Ben | Charlie |
|---|---|---|---|
| 0 | Finish AWS setup | ✅ AWS setup; repo skeleton | ✅ Done; start Phase 1 |
| 1 | ✅ Cognito; frontend skeleton | ✅ DynamoDB, SQS + DLQ, API Gateway → SQS | ✅ Router skeleton (rule-based recommendation) |
| 2 | ✅ CloudFront; polling UI | ✅ Read Lambda; catalog seed | ✅ CI/CD and first deploys |
| 3 | Agent-steps panel: built by Ben in Step 3.2 | ✅ Help test the agent | ✅ Tools, agent loop, fallback, agent-model pick (Ben) |
| 4 | Run UI, history page: built by Ben in Step 3.2 | Ownership and 404 tests | ✅ RUN handling, `autoRun` (Ben) |
| 5 | ✅ Alarms, SNS, dashboard | Terraform cleanup; IAM review ✅ in the security checklist (Logan) | ✅ Logs, metrics, fault injection, stuck-job recovery (Logan) |
| 6 | Demo recording (script: `docs/DEMO-SCRIPT.md`) | ✅ README (Logan) | ✅ Security checklist, final fixes (Logan) |

**Phase 1 goal ("walking skeleton"):** a new user can sign up, submit a prompt, and see a hard-coded recommendation, deployed entirely through Terraform and GitHub Actions. Build this before the agent.

**First deploy order:** `terraform apply -target=aws_ecr_repository.router` → run the deploy-router workflow once → `terraform apply`. The Router Lambda uses `lifecycle { ignore_changes = [image_uri] }`.

**If we fall behind, cut in this order:** dashboard polish → `autoRun` → `get_recent_prompts` tool → stuck-job recovery. **Never cut:** agent loop, fallback, ownership checks, DLQ alarm, Terraform + CI/CD.

---

## Your first task: AWS setup (Logan; Ben is done)

1. Open the console sign-in URL (private window if you're signed into a personal AWS account). Username `logan` or `ben`, temporary password from Charlie's DM. Set a new password.
2. Top-right username → **Security credentials** → **Assign MFA device** → authenticator app.
3. Same page → **Create access key** → "Command Line Interface." The secret shows once.
   *(If Charlie already gave you a key, use it now, then later create your own and delete his.)*
4. `aws --version` — install AWS CLI v2 if missing.
5. `aws configure --profile promptpilot` → key, secret, then type just `us-east-1` and just `json`.
6. `$env:AWS_PROFILE = "promptpilot"` (no `set`), then `aws sts get-caller-identity` → account `261806339870`, Arn ending in your username.
7. Optional Bedrock check:
   ```powershell
   Set-Content -Path messages.json -Encoding ascii -Value '[{"role":"user","content":[{"text":"Say hi in five words."}]}]'
   aws bedrock-runtime converse --region us-east-1 --model-id qwen.qwen3-next-80b-a3b --messages file://messages.json --query "output.message.content[?text].text" --output text
   ```
8. Post "done" in the group chat.

---

## Gotchas we already hit

- **PowerShell mangles inline JSON** (strips quotes, splits at spaces). Always put JSON in a file and pass `file://name.json`. Create files with `Set-Content -Encoding ascii` (not `Out-File`, which writes UTF-16).
- **`$env:AWS_PROFILE = "promptpilot"`** — no `set` in front; it only lasts for the current window.
- **`aws configure` prompts:** type only the value (`json`, not `output json`). Fix with `aws configure set output json --profile promptpilot`.
- **Placeholders like `<model-id>`** must be replaced; PowerShell treats `<` as an operator.
- **A generic `usage: aws [options]...` error** means part of the command was missing or split. Run one command per line.
- **Wrong account number from `get-caller-identity`** means you're on your personal profile.
- **Deploy role "Not authorized to perform sts:AssumeRoleWithWebIdentity":** GitHub sends an ID-based subject, `repo:BenjaminBHoffman@146292726/PromptPilot@1478295272:ref:refs/heads/main`. `github_repo` in `infra/variables.tf` must match that, and the workflow must run from `main`.
- **Lambda "image manifest ... media type ... is not supported":** build with `docker buildx build --platform linux/amd64 --provenance=false --sbom=false` (already in `deploy-router.yml`).
- **Lambda "Source image ... :latest does not exist":** run deploy-router before the full `terraform apply`.
- **Deploy-frontend `Invalid bucket name ""`:** a GitHub repository variable is missing or was added as a secret.
- **`https://cognito-idp.<cognito... is not a valid URL`:** `frontend/.env.local` still has placeholders; regenerate it from `terraform output` (see `frontend/README.md`) and restart `npm run dev`.
- **CI `terraform fmt -check` fails:** run `terraform fmt -recursive` in `infra` and commit.
- **Terraform "Invalid character" on every line:** the file has non-breaking spaces from a chat app; rewrite it from the repo or a file.
- **Vite "Current directory is not empty":** make sure you are in `frontend/`, then choose "Ignore files and continue." Never run it in the repo root.
- **`EntityAlreadyExists` for the GitHub OIDC provider:** the account already has one; `ci.tf` uses a `data` lookup instead of creating it.
- **Smoke test says outputs not found:** the full `terraform apply` hasn't run yet. Order: targeted apply → deploy-router workflow → full apply → smoke test.
- **Legacy or gated models** return `ResourceNotFoundException` or `AccessDeniedException`; pick another model from `aws bedrock list-foundation-models --region us-east-1 --by-output-modality TEXT --query "modelSummaries[?modelLifecycle.status=='ACTIVE'].[providerName,modelId]" --output table`.
- **OneDrive and Git:** OneDrive can lock or duplicate files inside `.git`. If Git acts strangely, move the repo outside OneDrive (for example `C:\dev\PromptPilot`).
- **Avoid collisions:** work on a branch (`git switch -c yourname/topic`) and merge through a pull request. If a push is rejected, run `git pull --rebase origin main`, then push again.
- **`terraform plan` fails with "alert_emails is empty":** `infra/terraform.tfvars` is missing; copy `terraform.tfvars.example` and fill in the addresses. Everyone who runs plan or apply needs it.
- **Fault injection:** set it with `terraform apply -var="fault_inject=throw"` (or `bad_model`) and turn it off with a plain `terraform apply`. Never use `aws lambda update-function-configuration --environment`: it replaces all of the Router's environment variables.
- **The DLQ alarm stays in ALARM:** it clears only when the DLQ is empty; purge it after looking at the message. A redrive won't rerun a prompt that's already FAILED.
- **Run the Router tests from `router` and the read-API tests from `read_api`:** both folders have a `conftest.py`, so one pytest session can't run both.
