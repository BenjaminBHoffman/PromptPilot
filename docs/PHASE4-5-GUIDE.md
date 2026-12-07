# Phase 4–5 Guide: Reliability, Observability, Security, Docs

> **Status:** written and unit-tested. Deploy and verify it with the steps below. When every box under "Done when" is ticked, Phases 4 and 5 are complete; then record the demo with `docs/DEMO-SCRIPT.md`.

**Goal:** a failed job retries in seconds and ends as FAILED in the app, every alarm emails the team, the dashboard shows real data, both fault modes work for the demo, and every security-checklist item is backed by a test or a command.

---

## What changed

### Router (`router/app/`)

| File | Change | Plan step |
|---|---|---|
| `handler.py` | When a job raises, the Router calls `ChangeMessageVisibility` so SQS retries it after 10 s, then 20 s, instead of waiting out the 30-minute visibility timeout. | 4.4 |
| `handler.py` | A retry takes over a prompt in `ROUTING` or a run in `RUNNING` that an earlier attempt left behind. It's allowed on a redelivery, or once `updatedAt` is older than the 5-minute timeout, and it's a conditional update on that `updatedAt`, so only one retry wins. A first delivery that finds a fresh claim is still treated as a duplicate. | 4.1 |
| `handler.py` | The third failure marks the prompt (or run) `FAILED` with an explanation. The message still moves to the DLQ, which sets off the alarm. | 4.4 |
| `handler.py` | `FAULT_INJECT=throw` now fires after the prompt is saved, so the app shows `ROUTING…` and then `Failed`. | 4.4 |
| `handler.py` | An `autoRun` run uses the prompt's ULID as its run ID, so a retry can find and finish it. | 4.1 |
| `handler.py`, `metrics.py` (new) | EMF metrics `AgentSteps`, `FallbackUsed`, and `JobFailures`; JSON log lines `attempt_failed`, `gave_up`, and `reclaimed`. | 4.2 |
| `agent.py` | One JSON log line per agent step (`event`, `promptId`, `step`, `tool`, `ms`, `ok`). `FAULT_INJECT=bad_model` replaces the agent's submitted model ID with a fake one before validation. | 4.2, 4.4 |

The normal flow is unchanged: same messages, items, statuses, and API.

### Everything else

| File | Change |
|---|---|
| `infra/monitoring.tf` | SNS topic and email subscriptions, five alarms, a dashboard, a saved Logs Insights query, and outputs |
| `infra/terraform.tfvars.example` | Template for the git-ignored `terraform.tfvars` with the alarm email addresses |
| `infra/api.tf` | Keeps `.pytest_cache` and `requirements-dev.txt` out of the read Lambda's zip (one line) |
| `read_api/handler.py` | A malformed `nextToken` returns 400 instead of 500 |
| `read_api/tests/`, `read_api/requirements-dev.txt` | Read API unit tests, including the security checklist's 404 test |
| `router/tests/` | `test_run.py`, `test_reliability.py`, `test_security.py`, `helpers.py`, `fixtures/sqs-run-event.json` |
| `.github/workflows/ci.yml` | The read-api job runs the new unit tests instead of a syntax check |
| `scripts/phase1-smoke-test.ps1` | The two checks that expected the Phase 1 hard-coded rules now accept any catalog model (still 15 checks) |
| `README.md`, `docs/` | Docs for all of the above, the security checklist, and the demo script |
| `CHANGES.md` | Deleted: it was the Phase 1 bundle's note and was meant to be removed before committing |

### How a failure plays out

With `FAULT_INJECT=throw`, or a real error such as Bedrock throttling:

| Time | Attempt | What happens |
|---|---|---|
| 0 s | 1 | The prompt is saved as `ROUTING`; the attempt fails; retry in 10 s |
| ≈10 s | 2 | The retry takes over the prompt; it fails; retry in 20 s |
| ≈30 s | 3 | It takes over again and fails; the prompt becomes `FAILED`; the message is back in 30 s |
| ≈60 s | — | SQS moves the message to the DLQ; the DLQ alarm emails the team |

Invalid input still fails at once and is never retried.

---

## Before you start

- Your AWS profile works: `$env:AWS_PROFILE = "promptpilot"`, then `aws sts get-caller-identity` shows account `261806339870` and your own username.
- Create the alert email file (git-ignored): `Copy-Item infra\terraform.tfvars.example infra\terraform.tfvars`, then put in the three addresses (Ben's new one, not his Pitt address). Send the same file to Ben and Charlie: `terraform plan` stops without it, so nobody can delete the alarm subscriptions by accident.

## Step A: Merge

From the repo root:

```powershell
git switch main
git pull
git switch -c logan/phase4-5
Expand-Archive -Path $HOME\Downloads\PromptPilot-phase4-5.zip -DestinationPath . -Force
git rm CHANGES.md

cd router;   python -m pytest; cd ..
cd read_api; python -m pip install -r requirements-dev.txt; python -m pytest; cd ..
cd infra;    terraform fmt -recursive; terraform validate; terraform plan; cd ..

git add -A
git status
git commit -m "Phase 4-5: retries, stuck-job recovery, metrics, alarms, fault injection, security tests, docs"
git push -u origin logan/phase4-5
```

Expect 52 Router tests and 17 read-API tests to pass. `terraform fmt` should change nothing. `terraform plan` should only **add** the monitoring resources (the SNS topic, one subscription per address, five alarms, the dashboard, and the query definition) and **update in place** `aws_lambda_function.read_api` (the `nextToken` fix). If it wants to change or destroy anything else, stop and check before applying.

Open a pull request and merge once `ci` passes (router, read-api, terraform, frontend). The merge touches `router/`, so deploy-router updates the Router automatically.

## Step B: Apply the infrastructure

After the merge, from `infra` on `main`:

```powershell
git switch main; git pull
cd infra
terraform apply
terraform output dashboard_url
```

Each address then gets an "AWS Notification - Subscription Confirmation" email. Click **Confirm subscription** (check spam). Then confirm none are pending:

```powershell
aws sns list-subscriptions-by-topic --topic-arn (terraform output -raw alerts_topic_arn) --query "Subscriptions[].[Endpoint,SubscriptionArn]" --output table
```

Every row should show an ARN, not `PendingConfirmation`.

## Step C: Check nothing broke

From the repo root:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\phase1-smoke-test.ps1 -UserA "you+a@pitt.edu" -UserB "you+b@pitt.edu" -Password "Smoke-Test-2026!"
```

It should end with `15 passed, 0 failed`. Then open the dashboard: the API requests, agent steps, and fallback widgets now show data (custom metrics take a minute or two to appear).

## Step D: Trigger each alarm once

Run these from `infra`. Alarm emails usually arrive within a few minutes of the trigger.

**1. DLQ and Router errors (and FAILED in the app)**

```powershell
terraform apply -var="fault_inject=throw"
```

In the app, submit **three** prompts: the Router-errors alarm needs more than 3 failures, and each prompt fails 3 times. Each shows `ROUTING…`, then about 30 seconds later `Failed: Gave up after 3 attempts (RuntimeError); the job went to the dead-letter queue.` Watch the attempts:

```powershell
aws logs tail /aws/lambda/promptpilot-router --since 5m --format short | Select-String "attempt_failed|gave_up"
```

About a minute after submitting, both messages are in the DLQ:

```powershell
aws sqs get-queue-attributes --queue-url (terraform output -raw dlq_url) --attribute-names ApproximateNumberOfMessages
```

Expect two emails: `promptpilot-router-errors` and `promptpilot-dlq-not-empty`. The DLQ one can take up to about 15 minutes if the DLQ had been idle for hours. Then turn the fault off and empty the DLQ (the prompts are already FAILED, so a redrive wouldn't rerun them):

```powershell
terraform apply
aws sqs purge-queue --queue-url (terraform output -raw dlq_url)
```

**2. Fallback rate**

```powershell
terraform apply -var="fault_inject=bad_model"
```

Submit one prompt. The recommendation card shows **Fallback used**, and the agent steps show two `submit_recommendation: invalid: model_id must be one of ...` lines. `promptpilot-fallback-rate` emails within a few minutes; because the alarm looks at a whole hour, it can take longer. Then run `terraform apply` to turn the fault off. The alarm returns to OK once fallbacks drop below 30% of the last hour's recommendations.

**3. Oldest message age**

Fast retries mean the queue never holds a job for 5 minutes on its own anymore, so pause the Router's polling, submit a prompt, and wait about 6 minutes:

```powershell
$uuid = terraform output -raw router_event_source_mapping_uuid
aws lambda update-event-source-mapping --uuid $uuid --no-enabled | Out-Null
# Submit a prompt in the app. It shows "Queued", then "Not found" while it waits. That's expected.
# After the promptpilot-queue-oldest-message email arrives:
aws lambda update-event-source-mapping --uuid $uuid --enabled | Out-Null
```

When polling resumes, the Router picks up the waiting prompt and recommends it normally (the app is still polling, so it appears). Re-enable polling in the same session: Terraform expects it on.

**4. API 5xx rate**

The API has no safe way to produce real 5xx errors (the `nextToken` bug that could is fixed), so test the email path directly:

```powershell
aws cloudwatch set-alarm-state --alarm-name promptpilot-api-5xx-rate --state-value ALARM --state-reason "Testing the alert email"
```

The email arrives within a minute, and CloudWatch puts the alarm back to OK at its next evaluation. The same command re-tests email delivery for any alarm.

## Step E: The developer view

- **Saved query:** CloudWatch → Logs Insights → **Queries** → `promptpilot/prompt-timeline`. Paste a prompt ID and run it. You'll see one `agent_step` line per tool call (with `tool`, `ms`, and `ok`) and then `recommended`; for a `throw` prompt, three `attempt_failed` lines (`attempt` 1–3) and `gave_up`. Prompt IDs are in the `recommended` and `attempt_failed` log lines, in DynamoDB (`SK = PROMPT#<id>`), and in the browser's network tab (`GET /prompts/<id>`).
- **Dashboard:** alarm states; API requests; agent steps; fallback rate; queue depth; oldest job age; DLQ depth; Router failures and duration; and a table of recent Router events.

## Step F: Security pass

Work through `docs/SECURITY-CHECKLIST.md`. Most items are proven by the unit tests from Step A. The rest are commands you run once: the bucket public-access blocks, the git secrets check, a live log check, and the two leftover Phase 1 checks. Tick the boxes as you go.

## Done when

- [ ] `ci` passes on `main` (router, read-api, terraform, frontend)
- [ ] All three addresses are confirmed in SNS
- [ ] The smoke test ends with `15 passed, 0 failed`
- [ ] Each of the five alarms fired once and its email arrived
- [ ] `throw` shows FAILED in the app and both messages reached the DLQ; `bad_model` shows **Fallback used**
- [ ] The dashboard shows real data, and the saved query shows one prompt's timeline
- [ ] `fault_inject` is back to `off` (a plain `terraform plan` shows no changes) and the DLQ is empty
- [ ] Every box in `docs/SECURITY-CHECKLIST.md` is ticked

---

## Notes

- **Cost:** 3 custom metrics, 7 alarm metrics (two of the alarms use 2 each), and 1 dashboard. These should fit in CloudWatch's free tier (10 custom metrics, 10 alarm metrics, 3 dashboards) unless the account uses it for something else.
- **Why the visibility timeout stays at 30 minutes:** it's 6× the Lambda timeout, so a slow job is never handed to a second Lambda while the first is still working on it. The Router shortens it only for a message whose attempt has already failed.
- **Changing the retry delays or the attempt count:** `RETRY_DELAY_SECONDS`, `MAX_RECEIVES`, and `STALE_SECONDS` at the top of `router/app/handler.py`. `MAX_RECEIVES` must match `maxReceiveCount` in `infra/routing.tf`, and `STALE_SECONDS` the Router's `timeout`.
- **Local tests:** run `python -m pytest` from `router` and from `read_api` separately; each folder has its own `conftest.py`.
