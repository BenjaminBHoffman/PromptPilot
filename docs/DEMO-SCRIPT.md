# Demo Script (Plan: Step 5.3)

About 5 minutes, recorded with voiceover, following the proposal's Demo Plan: a new user's path through the app first, then a developer view of what happens behind it.

**Goal labels:** the proposal's Demo Plan tags the history step G4 and the failure step G5, but its Goals list has no G5. Here the labels match the Goals:

| Goal | In the proposal |
|---|---|
| G1 | Sign up, log in, log out; each user sees only their own prompts and runs |
| G2 | Submit a prompt with a preference; the agent recommends; the UI shows its steps |
| G3 | Every prompt, recommendation, trace, and run is stored and shown in history, newest first |
| G4 | Failed jobs retry, go to the DLQ after three attempts, show as FAILED, and email the team |

---

## The day before

- Re-check the models are active (the command in the README's "Adding a model to the catalog", step 1), then run each catalog model once in the app with **Run on selected**.
- On the dashboard, every alarm is OK. All three SNS subscriptions are confirmed, the DLQ is empty, and `fault_inject` is `off` (a plain `terraform plan` shows no changes).
- Prepare:
  - two browser profiles: user A, a fresh address you can verify on camera, and user B, an already confirmed account such as `you+b@pitt.edu`;
  - the prompts below in a text file;
  - these tabs: the app, DynamoDB **Explore items** on the `promptpilot` table, Logs Insights with `promptpilot/prompt-timeline` open, the dashboard, the DLQ in the SQS console, and your email inbox.
- Warm up: run a couple of prompts so neither Lambda starts cold during the recording.

## Prompts

1. Easy, **Cheapest**: `Summarize this paragraph in two sentences: The meeting moved from Tuesday to Thursday because the projector broke, and lunch will still be provided.`
2. Hard coding question, **Best quality**: `Design a rate limiter in Go that allows 100 requests per minute per user, and include tests.`

In the Phase 2 comparison (`docs/agent-model-eval.txt`), prompts like these got Nemotron Nano 9B and DeepSeek V3.2.

---

## Script

### 0:00–0:20 Intro

One sentence on what PromptPilot does, over the architecture diagram from the README.

### 0:20–0:50 Sign up (G1)

User A signs up, enters the emailed code, and logs in. History is empty.

### 0:50–2:00 Two recommendations and the agent's steps (G2)

- Prompt 1 with **Cheapest** → a small model (Nemotron Nano 9B). Open **Agent steps**: it listed the models, estimated the cost on each, and submitted its choice. Point out the time per step and the estimated cost on the card.
- Prompt 2 with **Best quality** → a large model (DeepSeek V3.2). Read out its reason.

### 2:00–2:45 Run, override, compare (G2, G3)

- Prompt 1: **Run on recommended** → the response, tokens, latency, and cost.
- Prompt 2: pick another model in the dropdown and **Run on selected**, then compare its cost and latency with the recommendation's.

### 2:45–3:10 History survives signing out (G3)

History lists both prompts, newest first, with their models. Sign out, sign back in, and everything is still there.

### 3:10–4:30 Behind the scenes, and failures (G4)

Record this part separately and cut the waiting.

1. **DynamoDB:** prompt 1's item (`USER#<sub>` / `PROMPT#<id>`: status, recommendation, `agentTrace`, `usedFallback`) and its run (`PROMPT#<id>` / `RUN#<id>`: response, tokens, latency, cost).
2. **Logs Insights:** `promptpilot/prompt-timeline` for prompt 1 shows one `agent_step` line per tool call, then `recommended`. Mention that prompt text is never logged.
3. **Dashboard:** requests, agent steps, fallback rate, queue and DLQ depth, alarm states.
4. **Fault injection, `throw`** (run `terraform apply -var="fault_inject=throw"` from `infra` before this take):
   - Submit three prompts. Each shows `ROUTING…`.
   - Within about 30 seconds the log shows `attempt_failed` 1, 2, and 3, then `gave_up`, and the app shows **Failed**.
   - The DLQ now holds the messages.
   - Cut to the two alarm emails, `promptpilot-router-errors` and `promptpilot-dlq-not-empty`.
5. **Fault injection, `bad_model`** (`terraform apply -var="fault_inject=bad_model"`):
   - Submit a prompt. The card shows **Fallback used**.
   - The agent steps show two invalid submissions, yet the recommendation is still a real catalog model.
   - Then run `terraform apply` to turn the fault off.

### 4:30–5:00 Second user (G1)

Switch to user B's browser: their history is empty. The app has no per-prompt URLs, so show the isolation through the API. Either show the smoke test's "user B gets 404 for user A's prompt" check, or run this from `infra`, after replacing both placeholders:

```powershell
$api = (terraform output -raw api_url).TrimEnd('/')
$client = terraform output -raw cognito_client_id
$tokenB = aws cognito-idp initiate-auth --auth-flow USER_PASSWORD_AUTH --client-id $client --auth-parameters "USERNAME=you+b@pitt.edu,PASSWORD=REPLACE-WITH-B-PASSWORD" --query AuthenticationResult.AccessToken --output text
try { Invoke-WebRequest -Uri "$api/prompts/REPLACE-WITH-A-PROMPT-ID" -Headers @{ Authorization = "Bearer $tokenB" } -UseBasicParsing } catch { [int]$_.Exception.Response.StatusCode }
```

It prints `404`. User A's prompt ID is in the Logs Insights results from step 2.

---

## After recording

From `infra`: run `terraform apply` (fault injection off), then `aws sqs purge-queue --queue-url (terraform output -raw dlq_url)`. Check that every alarm is back to OK.
