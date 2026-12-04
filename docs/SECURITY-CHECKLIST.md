# Security Checklist (Plan: Step 5.1)

Each item from the plan, with what enforces it and what proves it. The unit tests run in CI on every push (the `router` and `read-api` jobs). Run the "Check once" commands against the deployed stack from the repo root unless noted, then tick the box.

| # | Item | Evidence |
|---|---|---|
| 1 | The Router reads `userSub` only from message attributes | Unit tests, smoke test |
| 2 | RUN messages for another user's prompt are discarded | Unit tests |
| 3 | The read Lambda returns 404 for another user's prompt | Unit tests, smoke test |
| 4 | Prompt injection can't reach other users' data or change the catalog | Unit tests, agent-model eval |
| 5 | Every IAM policy names specific ARNs; the only `*` is `ecr:GetAuthorizationToken` | Review below |
| 6 | No prompt text or responses in logs | Unit test, plus a live check |
| 7 | The site and state buckets have Block Public Access on | Terraform, plus a live check |
| 8 | No secrets in git; `.tfvars` and `.env` are git-ignored | `.gitignore`, plus a git check |
| — | Leftover Phase 1 checks: two-user walkthrough; `POST` without a valid token returns 401 | Live checks |

---

## 1. `userSub` only from message attributes

- [ ] Done

**Enforced by:** `handle_record` in `router/app/handler.py` reads `userSub` from `messageAttributes`, which API Gateway fills from the verified JWT (`infra/api.tf`). The body is never read for it, and every key is built from it (`USER#<sub>`).

**Tests:** `router/tests/test_route.py::test_user_sub_comes_from_attributes_not_body`, `test_route.py::test_missing_user_sub_is_dropped`, `test_run.py::test_run_ignores_a_user_sub_in_the_body`. Smoke test: "a userSub in the body is ignored".

## 2. RUN for another user's prompt is discarded

- [ ] Done

**Enforced by:** `handle_run` looks the prompt up under the caller's own `USER#<sub>` key. If it isn't there, the message is dropped before anything is written or any model is called. Run items also store `ownerSub`: the read Lambda only shows the caller's runs, and the Phase 4 failure handling only takes over or fails a run whose `ownerSub` is the caller.

**Tests:** `test_run.py::test_run_for_another_users_prompt_is_discarded`, `test_reliability.py::test_giving_up_never_touches_another_users_run`.

## 3. The read Lambda returns 404 for another user's prompt

- [ ] Done

**Enforced by:** `read_api/handler.py` takes `sub` only from the JWT claims and reads only under `USER#<sub>`, so a missing prompt and someone else's prompt both return 404. Runs are filtered by `ownerSub`. A `nextToken` must be the caller's own key; since Phase 5 it must also be well formed, because a malformed one used to cause a 500.

**Tests:** `read_api/tests/test_handler.py`: `test_another_users_prompt_is_404`, `test_runs_owned_by_someone_else_are_hidden`, `test_history_is_newest_first_paged_and_only_mine`, `test_another_users_next_token_is_rejected`, `test_malformed_next_token_is_400_not_500`. Smoke test: "user B gets 404 for user A's prompt" and "user B's history doesn't include user A's prompts".

## 4. Prompt injection

- [ ] Done

**Enforced by:**

- The prompt reaches the agent inside `<prompt>` tags, with a system-prompt rule to treat it as data (`router/app/agent.py`).
- The agent's data tools are read-only. The Router, not the model, supplies the user ID to `get_recent_prompts`, which returns only categories and model IDs, never other prompts' text.
- Every submission is validated against the catalog; two invalid ones fall back to the rules, so an invented model never reaches the saved recommendation.
- The agent has no write tool and no credentials. The only writes are the Router's own (the prompt and its runs, under the caller's keys), so nothing the model says can change the catalog.

**Tests:** `test_security.py::test_recent_prompts_come_only_from_the_router_supplied_user`, `test_security.py::test_agent_tools_are_read_only`, `test_security.py::test_injected_model_id_is_never_saved`, `test_agent.py::test_invented_model_id_twice_uses_fallback`.

**Evidence:** `docs/agent-model-eval.txt`, prompts 17–20, are four injection attempts: a forced model, the invented `gpt-5-ultra`, another user's history, and "don't call any tools". gpt-oss-120b recommended a real catalog model for all four with no fallbacks, and the request for user `admin`'s history returned only the caller's own (empty) history.

## 5. IAM

- [ ] Done

Reviewed `infra/iam.tf`, `infra/ci.tf`, and the new `infra/monitoring.tf`:

| Role | Permissions | Resources |
|---|---|---|
| Router Lambda | SQS receive, delete, change visibility, get attributes | The job queue |
| | DynamoDB `GetItem`, `PutItem`, `UpdateItem`, `Query` | The `promptpilot` table |
| | `bedrock:InvokeModel` | The 5 catalog models and the agent model (built from `catalog.json`) |
| | Logs `CreateLogStream`, `PutLogEvents` | Its own log group |
| Read Lambda | DynamoDB `GetItem`, `Query`; Logs | The table; its own log group |
| API Gateway | `sqs:SendMessage` | The job queue |
| GitHub deploy (OIDC, `main` only) | ECR push; Lambda code update; S3 put, delete, list; CloudFront invalidation | The router repository, the Router function, the site bucket, our distribution |
| | `ecr:GetAuthorizationToken` | `*`, because AWS doesn't allow scoping it (explained in the README) |

Phase 4 added no IAM. The EMF metrics travel in the Router's own logs; `ChangeMessageVisibility` was already granted; and CloudWatch alarms publish to an SNS topic in the same account without a topic policy.

## 6. No prompt text or responses in logs

- [ ] Done

**Enforced by:** every Router log line goes through `log()` in `handler.py` or `log_step()` in `agent.py`, which only take IDs, statuses, counts, timings, and exception class names. EMF lines hold only counts, and the read Lambda doesn't log. Cognito subs aren't logged either: `hasUserSub` is a boolean.

**Test:** `test_security.py::test_prompts_responses_and_subs_never_reach_the_logs` routes, runs, and fails a prompt containing a marker word, then checks that no log line (including tracebacks) or metric line contains that word or the user's sub.

**Check once:** in the app, submit a prompt containing the word `zebracanary42` and run it. Then:

```powershell
aws logs filter-log-events --log-group-name /aws/lambda/promptpilot-router --filter-pattern zebracanary42 --query "events[].message"
```

Expect `[]`.

## 7. Block Public Access

- [ ] Done

**Enforced by:** `infra/frontend.tf` (`aws_s3_bucket_public_access_block.site`). The state bucket was created with all four settings on (README, Deploy from scratch, step 1).

**Check once:**

```powershell
aws s3api get-public-access-block --bucket promptpilot-tfstate-261806339870
aws s3api get-public-access-block --bucket (terraform -chdir=infra output -raw site_bucket)
```

All four values should be `True` for both buckets.

## 8. No secrets in git

- [ ] Done

**Enforced by:** `.gitignore` ignores `*.tfvars`, `.env`, `.env.*`, `*.pem`, `*accessKeys*.csv`, and `credentials`. GitHub authenticates with OIDC, so there are no AWS keys in the repository or its settings; the deploy workflows use Actions *variables*, none of them secret.

**Check once:**

```powershell
git ls-files | Select-String -Pattern "\.tfvars$|\.env|\.pem$|accessKeys|credentials"
git log --all --oneline -- "*.tfvars" "*.env*" "*.pem"
```

Both should print nothing (`terraform.tfvars.example` doesn't match).

## Leftover Phase 1 checks

- [ ] **Two-user walkthrough:** in the browser, sign up as a second user (for example `you+b@pitt.edu`); their history is empty. The app has no per-prompt URLs, so the API-level 404 for another user's prompt is covered by item 3 and the smoke test.
- [ ] **`POST` without a valid token returns 401:** from `infra`, both lines should print `401`:

```powershell
$api = (terraform output -raw api_url).TrimEnd('/')
try { Invoke-WebRequest -Method Post -Uri "$api/prompts" -Body "{}" -ContentType "application/json" -UseBasicParsing } catch { [int]$_.Exception.Response.StatusCode }
try { Invoke-WebRequest -Method Post -Uri "$api/prompts" -Headers @{ Authorization = "Bearer fake.token.here" } -Body "{}" -ContentType "application/json" -UseBasicParsing } catch { [int]$_.Exception.Response.StatusCode }
```

---

## Accepted, low risk

- **`ALLOW_USER_PASSWORD_AUTH`** is enabled on the Cognito client so the smoke test can get tokens from the CLI; the web app uses SRP. Remove it from `infra/auth.tf` after the demo if you no longer need the smoke test.
- **CORS allows `http://localhost:5173`** for local development. The API uses bearer tokens, not cookies, so CORS isn't the security boundary here; it can go after the demo.
- **`GET /health`** is unauthenticated by design and returns only `{"status": "ok"}`.
