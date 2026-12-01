# PromptPilot: Implementation Plan

A step-by-step build plan for the PromptPilot MVP (RFC 0001), including the reviewer's suggestion to have **API Gateway send directly to SQS**.

**Last updated:** 2026-11-30

**Companion files:** `catalog.json` (the five catalog models with real prices; goes in `infra/`) and `PromptPilot-context-for-Claude.md` (paste into Claude for full project context).

**Status at a glance**

- ✅ Proposal submitted; we build to it with the two decisions below.
- ✅ AWS account set up: IAM users and group, budget alert, Terraform state bucket, MFA for root and `charlie`.
- ✅ Bedrock access confirmed; catalog and agent models verified with real calls; prices researched.
- ✅ All model checks done: Nemotron Nano 9B tested (with `/no_think`), quotas checked (100M tokens per minute on demand for every model we use), prices confirmed on the official pricing page.
- ✅ Test fixtures, `catalog.json`, `.gitignore`, `.gitattributes`, and docs committed. Ben is signed in; budget alerts use his new email.
- ✅ Repo skeleton and Phase 1 starter merged (see `docs/PHASE1-GUIDE.md`); Router tests pass in CI.
- ✅ **Phase 1 deployed and verified:** full stack applied with Terraform; Router deployed by GitHub Actions; smoke test passes 15/15; frontend live on CloudFront and working end to end.
- ✅ Automatic deploys on: merges to `main` that touch `router/` or `frontend/` deploy themselves.
- ⏳ Last Phase 1 checks: two-user browser walkthrough on the CloudFront site, and `POST /prompts` without a valid token returns 401.
- ⏳ Logan signing in to AWS with his own user.
- ⏭️ **Next: Phase 2, the agent loop (Charlie).**

**Team and ownership**

| Person | Owns |
|---|---|
| Logan Keebler | Frontend, Cognito auth, monitoring and alarms, demo video |
| Ben Hoffman | API Gateway, read Lambda, DynamoDB data model, Terraform |
| Charlie Mattern | Router agent (Bedrock, tools, agent loop), CI/CD |

**Timeline:** about 6 weeks. Each phase ends with a "Done when" check. Don't start the next phase until the current one passes, except where steps are marked as parallel.

**Project facts (for reference)**

| Item | Value |
|---|---|
| AWS account | `261806339870`, region `us-east-1` |
| Console sign-in | `https://261806339870.signin.aws.amazon.com/console` |
| IAM users | `charlie`, `logan`, `ben` in group `promptpilot-devs`; CLI profile `promptpilot` |
| Terraform state bucket | `promptpilot-tfstate-261806339870` (versioned, Block Public Access on) |
| Budget | `promptpilot-monthly`, $20/month, emails all three of us at 80% actual and 100% forecast |
| Catalog models (verified) | `nvidia.nemotron-nano-9b-v2`, `qwen.qwen3-next-80b-a3b`, `qwen.qwen3-coder-next`, `openai.gpt-oss-120b-1:0`, `deepseek.v3.2` |
| Agent candidates (tool use verified) | `qwen.qwen3-next-80b-a3b` (default), `openai.gpt-oss-120b-1:0`, `moonshotai.kimi-k2.5` |
| Model prices (per 1M tokens, in / out) | Nemotron Nano 9B $0.06 / $0.23; Qwen3 Next $0.15 / $1.20; Qwen3 Coder Next $0.50 / $1.20; gpt-oss-120b $0.15 / $0.60; DeepSeek V3.2 $0.62 / $1.85; Kimi K2.5 $0.60 / $3.00 |
| Backup cheap model | `openai.gpt-oss-20b-1:0` ($0.07 / $0.30), if Nemotron's answers are too weak |
| Quotas | 100,000,000 tokens per minute on demand for every model we use, so throttling isn't a concern |
| GitHub repository | `https://github.com/BenjaminBHoffman/PromptPilot` |
| OIDC subject (`github_repo`) | `BenjaminBHoffman@146292726/PromptPilot@1478295272` (GitHub sends numeric IDs; see Phase 1 lessons) |
| Get deployed values | From `infra`: `terraform output` (API URL, CloudFront domain, Cognito IDs, bucket, distribution ID, deploy role ARN, queue URL) |
| GitHub OIDC provider | Already existed in the account; `ci.tf` looks it up rather than creating it. It must list `sts.amazonaws.com` as a client ID. |
| Local repo path (Charlie) | `C:\Users\kurt_\OneDrive\Documents\School\CS1660\PromptPilot` |
| Not usable | `meta.llama3-3-70b-instruct` (Legacy), `openai.gpt-6-*` (require an AWS Sales agreement) |

**Decisions made**

- **Agent flow:** the agent recommends a model and the user runs it. `POST /prompts` also accepts an optional `autoRun: true` that makes the Router run the recommended model right away.
- **Reviewer change:** both `POST` routes go straight from API Gateway to SQS. The old API Lambda becomes a read-only Lambda for the `GET` routes, and the Router takes over input validation and ownership checks.
- **Proposal:** we are not revising the proposal. We build to it, with the two changes above.

**Model behavior notes**

- **Reasoning text.** Nemotron Nano 9B writes its thinking first and ends it with `</think>`. Sending `/no_think` as the system prompt turns that off (tested). The Router always sends `/no_think` to Nemotron, and for every model keeps only the text after `</think>` if one appears, since gpt-oss and DeepSeek can also return reasoning.
- **Output limits.** gpt-oss-120b has a 128,000-token context window and returns at most 16,384 tokens per response, so the Router never sets `maxTokens` above 16,384 for it.

**Phase 1 lessons (all fixed in the repo)**

- **GitHub's OIDC subject uses numeric IDs:** `repo:BenjaminBHoffman@146292726/PromptPilot@1478295272:ref:refs/heads/main`. `github_repo` in `infra/variables.tf` uses that format. A plain `owner/name` subject gives "Not authorized to perform sts:AssumeRoleWithWebIdentity."
- **The GitHub OIDC provider already existed** in the account, so `ci.tf` looks it up with a `data` block.
- **Lambda rejects images with attestation manifests.** `deploy-router.yml` builds with `docker buildx build --platform linux/amd64 --provenance=false --sbom=false`.
- **The Router image must exist before the Lambda:** targeted apply → deploy-router → full apply. The workflow pushes both the SHA and `latest` tags.
- **SQS's reply to `POST` isn't JSON,** so clients must not parse it. The browser generates the prompt ID itself.
- **GitHub repository variables, not secrets,** feed the deploy workflows.
- **Run `terraform fmt -recursive` before committing,** and never paste code from chat apps (they insert non-breaking spaces).
- **Run Vite only inside `frontend/`.** In the repo root, its "Remove existing files" option would delete the repo.

**Windows tips:** put JSON for AWS CLI arguments in files and pass them as `file://name.json`, created with `Set-Content -Encoding ascii`. Set the profile with `$env:AWS_PROFILE = "promptpilot"` (no `set` in front) in every new PowerShell window. Keep the repo outside OneDrive if you see strange Git errors (OneDrive can lock files in `.git`). Work on branches and merge through pull requests so changes don't collide. Models can be marked legacy at any time; re-check with `aws bedrock list-foundation-models --region us-east-1 --by-output-modality TEXT --query "modelSummaries[?modelLifecycle.status=='ACTIVE'].[providerName,modelId]" --output table` before the demo.

---

## Phase 0: Decisions and setup (days 1–3)

These steps remove the biggest unknowns before anyone writes real code.

### Step 0.1: Repository skeleton (Ben)

```
PromptPilot/
├── .gitignore  .gitattributes        # already committed
├── docs/                  # implementation plan + context file (committed)
├── infra/                 # Terraform root module
│   ├── backend.tf  providers.tf  variables.tf  outputs.tf
│   ├── frontend.tf  auth.tf  api.tf  routing.tf  data.tf
│   ├── iam.tf  monitoring.tf  ci.tf  catalog.tf
│   └── catalog.json       # the 5 catalog models (committed)
├── router/                # Router Lambda (container)
│   ├── Dockerfile
│   ├── app/handler.py  app/agent.py  app/tools.py  app/fallback.py
│   └── tests/fixtures/    # messages.json, tool-messages.json, tool-config.json, system-nothink.json (committed)
├── read_api/              # read-only Lambda (zip)
│   └── handler.py
├── frontend/              # Vite + React
└── .github/workflows/     # ci.yml, deploy-router.yml, deploy-frontend.yml
```

Create the missing folders and empty files on a branch, merge through a pull request, and leave the committed files above as they are.

**Done when:** Logan can run AWS commands as his own user (Ben and Charlie already can), and the repo skeleton is merged to `main`.

---

## Phase 1: Walking skeleton (week 1–2)

Get the whole path working end to end with a **hard-coded recommendation**: browser → API Gateway → SQS → Router → DynamoDB → browser. The agent comes later.

### Step 1.1: Terraform foundation (Ben)

1. `backend.tf`: S3 backend with `use_lockfile = true`.
2. `data.tf`: one DynamoDB table `promptpilot`, on-demand, keys `PK` and `SK` (both strings).
3. `catalog.tf`: seed the model items from `catalog.json` with `aws_dynamodb_table_item`.

The five catalog items, with real prices, are already drafted in `infra/catalog.json`. Each item looks like this:

```json
{
  "PK": "CATALOG",
  "SK": "MODEL#qwen3-next-80b",
  "displayName": "Qwen3 Next 80B A3B",
  "bedrockModelId": "qwen.qwen3-next-80b-a3b",
  "parameters": "80B total, about 3B active (mixture of experts)",
  "contextWindow": 128000,
  "priceInPer1M": 0.15,
  "priceOutPer1M": 1.20,
  "speedTier": "fast",
  "strengths": ["general tasks", "tool use", "balanced quality and cost"]
}
```

### Step 1.2: Cognito (Logan, in parallel)

1. `auth.tf`: user pool with email sign-up, email verification, and a password policy.
2. App client with no client secret (it's a browser app) and token lifetime of 1 hour.
3. Output the pool ID and client ID for the frontend.

### Step 1.3: SQS queues (Ben)

In `routing.tf`:

1. **Job queue** (standard): visibility timeout **30 minutes** (6× the Router's 5-minute timeout).
2. **DLQ** with a redrive policy, `maxReceiveCount = 3`.

### Step 1.4: API Gateway with direct SQS integration (Ben)

In `api.tf`, create an HTTP API with a JWT authorizer pointing at the Cognito pool, then one integration per write route.

**IAM role for API Gateway:** allows only `sqs:SendMessage` on the job queue.

**`POST /prompts` → SQS:**

```hcl
resource "aws_apigatewayv2_integration" "submit_prompt" {
  api_id              = aws_apigatewayv2_api.http.id
  integration_type    = "AWS_PROXY"
  integration_subtype = "SQS-SendMessage"
  credentials_arn     = aws_iam_role.apigw_to_sqs.arn
  payload_format_version = "1.0"

  request_parameters = {
    QueueUrl    = aws_sqs_queue.jobs.url
    MessageBody = "$request.body"
    MessageAttributes = jsonencode({
      type    = { DataType = "String", StringValue = "ROUTE" }
      userSub = { DataType = "String", StringValue = "$${context.authorizer.claims.sub}" }
    })
  }
}
```

**`POST /prompts/{id}/runs` → SQS:** same pattern, with `type = "RUN"` and a `promptId` attribute mapped from `$${request.path.id}`.

> **Verify this mapping first.** Deploy just this route, send a test request, and look at the message in the SQS console. The `userSub` attribute must contain the real Cognito `sub`. If the attribute mapping won't interpolate the claim, you have two fallbacks: switch these routes to a REST API with a VTL mapping template, or put a tiny Lambda back in front of SQS for writes only.

**Prompt IDs:** the browser generates a **ULID** and sends it in the body (`{ "promptId": "...", "text": "...", "preference": "cheapest", "autoRun": false }`). ULIDs sort by time, so newest-first queries still work. The Router validates the format.

**Throttling:** set a default route throttle (for example 5 requests/second, burst 10) so nobody can flood the queue.

### Step 1.5: Read-only Lambda (Ben)

`read_api/handler.py` serves:

| Route | DynamoDB call |
|---|---|
| `GET /prompts` | Query `PK = USER#<sub>`, `begins_with(SK, "PROMPT#")`, newest first, limit 20 |
| `GET /prompts/{id}` | GetItem `USER#<sub>` / `PROMPT#<id>`, then Query `PK = PROMPT#<id>` for runs |
| `GET /models` | Query `PK = CATALOG` |
| `GET /health` | Return 200 (no auth) |

Rules:

- Always take `sub` from `event.requestContext.authorizer.jwt.claims.sub`. Never from the path, query, or body.
- If the prompt item isn't found under the caller's `USER#<sub>`, return 404. This is also how another user's prompt looks.
- IAM: `dynamodb:GetItem` and `dynamodb:Query` on the table only.

### Step 1.6: Router Lambda, skeleton version (Charlie)

1. `router/Dockerfile` based on the AWS Lambda Python 3.12 base image.
2. Event source mapping from the job queue, **batch size 1**, with `ReportBatchItemFailures` on.
3. Handler logic for a **ROUTE** message:
   1. Read `userSub` and `type` from **message attributes**. Ignore any `userSub` in the body.
   2. Validate the body: ULID format, text length 1–32,000, preference in the allowed list. If invalid, write the prompt as `FAILED` with the error and **delete the message** (don't retry bad input).
   3. `PutItem` the prompt with `status = ROUTING` and `ConditionExpression: attribute_not_exists(SK)`. If the condition fails, this is a duplicate delivery, so stop.
   4. **For now, hard-code** a recommendation (the cheapest model in the catalog, `nemotron-nano-9b-v2`).
   5. Update the item to `RECOMMENDED`.
4. IAM: SQS receive, delete, change visibility on the job queue; DynamoDB `GetItem`, `PutItem`, `UpdateItem`, `Query` on the table.

Example prompt item after this step:

```json
{
  "PK": "USER#3f2a...",
  "SK": "PROMPT#01JD8X4K9Q...",
  "text": "Summarize this paragraph...",
  "preference": "cheapest",
  "status": "RECOMMENDED",
  "recommendation": { "modelId": "nemotron-nano-9b-v2", "reason": "hard-coded", "alternatives": [] },
  "agentTrace": [],
  "usedFallback": true,
  "createdAt": "2026-11-10T18:02:11Z",
  "updatedAt": "2026-11-10T18:02:13Z"
}
```

### Step 1.7: Frontend, skeleton version (Logan)

1. `frontend/`: Vite + React. Use the Amplify Auth library for Cognito sign-up, verification, login, and logout.
2. `frontend.tf`: private S3 site bucket, CloudFront with Origin Access Control, HTTPS.
3. Pages:
   - **Login / sign-up**
   - **New prompt:** text box, preference picker, Recommend button. Generate the ULID in the browser.
   - **Prompt detail:** polls `GET /prompts/{id}` every 2 seconds. Treat a **404 in the first ~10 seconds as "Queued"**, since the Router hasn't written the item yet.

### Step 1.8: CI/CD (Charlie)

1. `ci.tf`: ECR repository (keep last 10 images), a lookup of the account's existing GitHub OIDC provider (it already existed, so Terraform reads it instead of creating it), and the deploy role. Trust policy limited to `repo:BenjaminBHoffman@146292726/PromptPilot@1478295272:ref:refs/heads/main` (GitHub's ID-based subject format).
2. `deploy-router.yml`: on push to `main` touching `router/**` → build a single linux/amd64 image (`--provenance=false --sbom=false`, which Lambda requires), tag with git SHA and `latest`, push to ECR, `aws lambda update-function-code`, `aws lambda wait function-updated`. On the very first run it skips the update because the Lambda doesn't exist yet.
3. `deploy-frontend.yml`: on push to `main` touching `frontend/**` → build, `aws s3 sync`, CloudFront invalidation.
4. `ci.yml`: on every push and pull request → unit tests, `docker build`, `terraform fmt -check`, `terraform validate`, and the frontend build.
5. In `routing.tf`, add `lifecycle { ignore_changes = [image_uri] }` to the Router Lambda so CI deploys and Terraform don't fight.

First deploy order (done): targeted apply of ECR and the deploy role → run `deploy-router` once → `terraform apply`. Full steps in `docs/PHASE1-GUIDE.md`.

**Done when:** a new user can sign up, submit a prompt, and see a (hard-coded) recommendation appear in the browser, deployed entirely through Terraform and GitHub Actions. ✅ Met; remaining checks are listed in the status at the top.

**Verify with:** `scripts/phase1-smoke-test.ps1` (15 checks: auth, happy path, user isolation, a spoofed `userSub` ignored, bad input marked FAILED, duplicates stored once, history order).

---

## Phase 2: The agent (week 3)

Replace the hard-coded recommendation with the real agent loop. This is the core of the project.

### Step 2.1: Tool definitions (Charlie)

Define the four tools in Converse API format (`toolSpec` with a JSON schema):

| Tool | Input | What the Router does | Returns |
|---|---|---|---|
| `get_candidate_models` | none | Query `PK = CATALOG` (cached 5 min) | name, size, context, price, speed, strengths for each model |
| `estimate_cost` | `model_ids: string[]` | Count prompt tokens; estimate output length by prompt type; multiply by catalog prices | cost and expected speed per model |
| `get_recent_prompts` | `limit: int (max 10)` | Query this user's last prompts; **Router supplies `userSub`, not the model** | category and chosen model of each |
| `submit_recommendation` | `model_id, reason, alternatives[2], category` | Validate against the schema and the catalog | ends the loop |

Example `toolSpec`:

```python
SUBMIT_RECOMMENDATION = {
    "toolSpec": {
        "name": "submit_recommendation",
        "description": "Submit your final model recommendation. Call this exactly once, last.",
        "inputSchema": {"json": {
            "type": "object",
            "properties": {
                "model_id": {"type": "string"},
                "reason": {"type": "string", "maxLength": 400},
                "alternatives": {"type": "array", "items": {"type": "string"},
                                  "minItems": 2, "maxItems": 2},
                "category": {"type": "string",
                             "enum": ["summarize", "rewrite", "qa", "coding", "reasoning", "creative", "other"]}
            },
            "required": ["model_id", "reason", "alternatives", "category"]
        }}
    }
}
```

### Step 2.2: The agent loop (Charlie)

`router/app/agent.py`, in outline:

```python
MAX_STEPS = 6

def run_agent(prompt_item, user_sub):
    messages = [{"role": "user", "content": [{"text": build_user_message(prompt_item)}]}]
    trace, retries_left = [], 1

    for step in range(MAX_STEPS):
        resp = bedrock.converse(
            modelId=ROUTER_MODEL_ID,
            system=[{"text": SYSTEM_PROMPT}],
            messages=messages,
            toolConfig={"tools": ALL_TOOLS},
            inferenceConfig={"maxTokens": 800, "temperature": 0.2},
        )
        msg = resp["output"]["message"]
        messages.append(msg)

        tool_uses = [c["toolUse"] for c in msg["content"] if "toolUse" in c]
        if not tool_uses:                      # model answered in text instead of a tool
            messages.append(nudge("Call submit_recommendation to finish."))
            continue

        results = []
        for tu in tool_uses:
            if tu["name"] == "submit_recommendation":
                ok, error = validate_submission(tu["input"])
                if ok:
                    trace.append(step_record(tu, "submitted"))
                    return tu["input"], trace, False          # used_fallback = False
                if retries_left == 0:
                    break
                retries_left -= 1
                results.append(tool_error(tu, error))
            else:
                output = TOOLS[tu["name"]](tu["input"], prompt_item, user_sub)
                results.append(tool_result(tu, output))
            trace.append(step_record(tu, summarize(results[-1])))

        messages.append({"role": "user", "content": results})

    return fallback_recommendation(prompt_item), trace, True   # used_fallback = True
```

Key points:

- **The system prompt** states the job, the user's preference, the rules ("only recommend models returned by get_candidate_models," "always call estimate_cost before deciding"), and that it must finish with `submit_recommendation`.
- **Every tool result** goes back as a `toolResult` block with the matching `toolUseId`. Errors use `"status": "error"` so the model sees what went wrong.
- **The trace** stores short summaries (tool name, one-line result, milliseconds), never full outputs, to keep items small.

### Step 2.3: Rule-based fallback (Charlie)

`router/app/fallback.py`: a simple table, for example:

| Preference | Short prompt | Long or coding prompt |
|---|---|---|
| cheapest | smallest model | smallest model with enough context |
| fastest | fastest-tier model | fastest-tier model |
| best quality | largest model | largest model |
| balanced | mid-size model | largest model |

Mark `usedFallback = true` in the item so the UI and metrics can show it.

### Step 2.4: Pick the agent model (Charlie)

1. Write about **20 test prompts** (easy, hard, coding, creative, and a few prompt-injection attempts).
2. Run each through the three verified candidates: `qwen.qwen3-next-80b-a3b` (current default), `openai.gpt-oss-120b-1:0`, and `moonshotai.kimi-k2.5`. All three passed a single-tool test during setup, but this is the real test: the full four-tool loop, multi-step, with schema validation.
3. Record: fallback rate, average steps, average latency, and cost per recommendation.
4. Keep the model with the **lowest fallback rate** that's affordable. Put it in `var.router_model_id`. If the winner is Kimi K2.5, add its ARN to the Router's IAM policy, since it isn't a catalog model.

### Step 2.5: Tests without spending tokens (Charlie)

Record real Bedrock responses once, save them as JSON fixtures, and replay them in unit tests. Cover at least: a normal run, the model inventing a model ID, the model never calling submit, the model replying in plain text, and hitting the step cap.

**Done when:** real prompts get agent recommendations with a trace, the fallback works, and `ci.yml` passes using recorded fixtures.

---

## Phase 3: Runs, history, and the agent-steps UI (week 4)

### Step 3.1: RUN handling in the Router (Charlie)

For a **RUN** message:

1. **Ownership check:** `GetItem USER#<userSub> / PROMPT#<promptId>`. If missing, discard the message and log it. This is what stops one user from running another user's prompt.
2. **Ready check:** if the prompt isn't `RECOMMENDED`, write the run as `FAILED` with "prompt not ready."
3. `PutItem` the run (`PK = PROMPT#<id>`, `SK = RUN#<ulid>`, `ownerSub`, `status = RUNNING`) with `attribute_not_exists(SK)`.
4. Call the chosen model with Converse (`maxTokens` cap, for example 1,024, and never above the model's limit; gpt-oss-120b allows 16,384). For Nemotron, send `/no_think` as the system prompt. For every model, keep only the text after `</think>` if one appears, and record the full output token count for cost.
5. Write the response, input and output tokens, latency, cost, and `status = DONE`.
6. On throttling or 5xx: let SQS retry. On validation errors: mark `FAILED` and delete the message.

If `autoRun` was set on the prompt, the Router does steps 3–5 right after the recommendation instead of waiting for a RUN message.

Add `bedrock:InvokeModel` on the **specific foundation-model ARNs** from the catalog, plus the agent model, to the Router's role. All our verified models work with plain model IDs, so no inference-profile ARNs are needed. Build the list in Terraform from `catalog.json` so adding a model updates IAM automatically:

```hcl
resources = [
  for m in local.catalog :
  "arn:aws:bedrock:us-east-1::foundation-model/${m.bedrockModelId}"
]
```

The result looks like `arn:aws:bedrock:us-east-1::foundation-model/qwen.qwen3-next-80b-a3b`.

### Step 3.2: Frontend features (Logan)

1. **Recommendation card:** model, reason, two alternatives, estimated cost, and a "Fallback used" badge when relevant.
2. **Agent steps panel:** a timeline from `agentTrace` (tool, one-line summary, ms). This is what makes the agent visible in the demo.
3. **Run buttons:** "Run on recommended" and a dropdown to override with any catalog model.
4. **Run result:** response text, tokens, latency, cost. Poll until `DONE` or `FAILED`.
5. **History page:** newest first, with pagination.

**Done when:** a user can submit, see the agent's steps, run on the recommendation or an override, and find everything in their history after logging out and back in.

---

## Phase 4: Reliability and observability (week 5)

### Step 4.1: Stuck-job recovery (Charlie)

When the Router picks up a message for an item already in `ROUTING` or `RUNNING`, check `updatedAt`. If it's older than the 5-minute function timeout, the previous attempt crashed, so re-claim it with a conditional update on `updatedAt`. Otherwise, it's a duplicate in flight, so stop.

### Step 4.2: Structured logs and custom metrics (Charlie)

1. Log JSON lines with `promptId`, `runId`, `step`, `tool`, `ms`, `ok`. **Never log prompt text or responses.**
2. Emit two Embedded Metric Format metrics: `AgentSteps` and `FallbackUsed`.
3. Set log retention to 14 days in Terraform.

### Step 4.3: Alarms, SNS, and dashboard (Logan)

In `monitoring.tf`:

| Alarm | Threshold |
|---|---|
| DLQ messages | ≥ 1 |
| Router errors | > 3 in 5 minutes |
| Oldest message age in job queue | > 5 minutes |
| API Gateway 5xx rate | > 5% |
| FallbackUsed | > 30% of recommendations in 1 hour |

All alarms notify one SNS topic with email subscriptions for all three of you (use Ben's new address). Each address must click the confirmation link AWS emails before alerts arrive. Build one dashboard with requests, agent steps, fallback rate, queue depth, DLQ depth, and errors.

Save this **Logs Insights query** for debugging and the demo:

```
fields @timestamp, step, tool, ms, ok
| filter promptId = "01JD8X4K9Q..."
| sort @timestamp asc
```

### Step 4.4: Fault injection for the demo (Charlie)

Add a Router environment variable `FAULT_INJECT` (dev only):

- `throw`: raise an exception on ROUTE, to show three retries → DLQ → alarm email → prompt marked FAILED. A small handler on DLQ arrival (or the Router's final attempt, using the `ApproximateReceiveCount` attribute) marks the item `FAILED`.
- `bad_model`: replace the agent's submitted model ID with a fake one, to show the fallback kicking in.

Make sure both default to off in Terraform.

**Done when:** each alarm has been triggered once on purpose and the email arrived, the dashboard shows real data, and both fault modes work.

---

## Phase 5: Security pass, docs, and demo (week 6)

### Step 5.1: Security checklist (everyone)

- [ ] Router reads `userSub` **only** from message attributes.
- [ ] RUN messages for another user's prompt are discarded (test it).
- [ ] Read Lambda returns 404 for another user's prompt (test it).
- [ ] Prompt-injection test prompts can't reach other users' data or change the catalog.
- [ ] Every IAM policy names specific ARNs; the only `*` is `ecr:GetAuthorizationToken`, explained in the README.
- [ ] No prompt text or responses in logs.
- [ ] Site and state buckets have Block Public Access on.
- [ ] No secrets in git; `.tfvars` and `.env` are git-ignored.

### Step 5.2: README (Ben)

Cover: architecture diagram, fresh-clone-to-deploy steps, how to add a model to the catalog, how to run tests, the `ecr:GetAuthorizationToken` justification, and teardown (`terraform destroy`).

### Step 5.3: Record the demo (Logan leads)

1. **Re-check models** a day before recording: run the active-models command from the Windows tips at the top and test each catalog model once, in case one was marked legacy. Also glance at the Qwen3 Next and Qwen3 Coder Next model cards to confirm their context windows (the catalog uses a safe 128,000).
2. **Warm up** before recording: run a few prompts so the Lambdas aren't cold.
3. Script it against the Demo Plan and time each segment.
4. Record the user flow and the developer view separately, then edit together.
5. Check that each segment's goal label matches the Goals in the proposal.

**Done when:** the demo is recorded, the README is complete, and a teammate who didn't write the Terraform can deploy from a fresh clone.

---

## If you fall behind: what to cut

Cut in this order, starting with item 1:

1. Saved Logs Insights query and dashboard polish (keep the alarms)
2. `autoRun` flag (users click Run instead)
3. `get_recent_prompts` tool (the agent still has two tools plus submit)
4. Stuck-job re-claim (rely on retries and the queue-age alarm)

**Never cut:** the agent loop, the fallback, the ownership checks, the DLQ alarm, or Terraform plus CI/CD. Those are the core of the grade and the demo.

---

## Quick reference: who does what, when

| Week | Logan | Ben | Charlie |
|---|---|---|---|
| 0 | Own AWS setup | ✅ AWS setup; repo skeleton | ✅ Done; start Phase 1 |
| 1 | ✅ Cognito, frontend skeleton | ✅ DynamoDB, SQS, API Gateway → SQS | ✅ Router skeleton |
| 2 | ✅ CloudFront, polling UI | ✅ Read Lambda, catalog seed | ✅ CI/CD, first deploys |
| 3 | Agent-steps panel (mocked data) | Help test the agent | Tools, agent loop, fallback, model pick |
| 4 | Run UI, history page | Ownership and 404 tests | RUN handling, autoRun |
| 5 | Alarms, SNS, dashboard | Terraform cleanup, IAM review | Logs, metrics, fault injection, stuck jobs |
| 6 | Demo recording | README | Security checklist, final fixes |
