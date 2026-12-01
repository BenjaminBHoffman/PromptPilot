# Phase 1 Guide: Walking Skeleton

**Goal:** a new user signs up, submits a prompt, and sees a (rule-based) recommendation in the browser, all deployed through Terraform and GitHub Actions.

This starter fills in every Phase 1 piece. Each owner reviews their part before merging.

| Piece | Files | Owner | Plan step |
|---|---|---|---|
| DynamoDB table + catalog seed | `infra/data.tf`, `infra/catalog.tf` | Ben | 1.1 |
| Cognito | `infra/auth.tf` | Logan | 1.2 |
| SQS queue + DLQ | `infra/routing.tf` | Ben | 1.3 |
| HTTP API, API Gateway → SQS, read Lambda | `infra/api.tf`, `read_api/handler.py` | Ben | 1.4, 1.5 |
| Router Lambda (rule-based) + tests | `router/`, `infra/routing.tf` | Charlie | 1.6 |
| Site bucket + CloudFront, React starter | `infra/frontend.tf`, `frontend/` | Logan | 1.7 |
| ECR, GitHub OIDC, deploy role, workflows | `infra/ci.tf`, `.github/workflows/` | Charlie | 1.8 |
| IAM for everything | `infra/iam.tf` | Ben (everyone reviews) | all |

---

## Before you start

- **Terraform 1.10 or newer:** `winget install Hashicorp.Terraform`, then `terraform -version`.
- **Python 3.12** for the Router tests.
- **Node 20+** for the frontend (Logan).
- **AWS profile:** `$env:AWS_PROFILE = "promptpilot"`, then `aws sts get-caller-identity` shows account `261806339870`.
- **GitHub repo name:** `infra/variables.tf` sets `github_repo = "BenjaminBHoffman/PromptPilot"`. It must match the repository exactly (check with `git remote -v`), or the deploy role won't trust your workflows.

---

## Step A: Merge the code

1. On a branch, run the Router tests and format the Terraform:
   ```powershell
   cd router
   python -m pip install -r requirements-dev.txt
   python -m pytest
   cd ..\infra
   terraform fmt -recursive
   terraform init -backend=false
   terraform validate
   ```
2. Commit, push, open a pull request, and wait for `ci` to pass.
3. Merge to `main`. The deploy role only trusts `main`, so deploys run from there.

## Step B: Create the CI/CD pieces first

The Router Lambda needs an image in ECR before it can exist, and the deploy workflow needs its role. From `infra/` on `main`:

```powershell
terraform init
terraform apply -target="aws_ecr_lifecycle_policy.router" -target="aws_iam_role_policy.github_deploy"
```

This creates ECR and the deploy role, and looks up the account's existing GitHub OIDC provider. Because the deploy role can write to the site bucket and invalidate CloudFront, it also creates those two, which takes about 5–15 minutes for CloudFront.

Commit the new `infra/.terraform.lock.hcl` so everyone uses the same provider versions.

> **The OIDC provider already existed in our account,** so `ci.tf` looks it up with a `data` block instead of creating it. It must list `sts.amazonaws.com` as a client ID; check with `aws iam get-open-id-connect-provider --open-id-connect-provider-arn arn:aws:iam::261806339870:oidc-provider/token.actions.githubusercontent.com --query ClientIDList`.

## Step C: Push the first Router image

1. Get the role ARN: `terraform output -raw github_deploy_role_arn`
2. On GitHub: **Settings → Secrets and variables → Actions → Variables → New repository variable**: `AWS_DEPLOY_ROLE_ARN` = that ARN.
3. **Actions → deploy-router → Run workflow** (on `main`). If it fails with "Not authorized to perform sts:AssumeRoleWithWebIdentity," `github_repo` doesn't match the repository or the run wasn't on `main`. It pushes the image as both the commit SHA and `latest`. The "Update Lambda" step says the function isn't created yet; that's expected.

## Step D: Create everything else

```powershell
terraform apply
terraform output
```

Then add these repository variables from the outputs, for the frontend workflow:

| Variable | Output |
|---|---|
| `API_URL` | `api_url` |
| `COGNITO_USER_POOL_ID` | `cognito_user_pool_id` |
| `COGNITO_CLIENT_ID` | `cognito_client_id` |
| `SITE_BUCKET` | `site_bucket` |
| `CLOUDFRONT_DISTRIBUTION_ID` | `cloudfront_distribution_id` |

## Step E: Verify the API Gateway → SQS mapping (do this before building on it)

This checks the one risky piece: that the caller's Cognito `sub` really reaches the Router as a message attribute. Run from `infra/`:

```powershell
$pool   = terraform output -raw cognito_user_pool_id
$client = terraform output -raw cognito_client_id
$api    = (terraform output -raw api_url).TrimEnd('/')

# Test user (use your own email and a password with upper, lower, number, symbol, and no commas)
aws cognito-idp sign-up --client-id $client --username you@pitt.edu --password "Test-Pass-2026!"
aws cognito-idp admin-confirm-sign-up --user-pool-id $pool --username you@pitt.edu
$token = aws cognito-idp initiate-auth --auth-flow USER_PASSWORD_AUTH --client-id $client --auth-parameters USERNAME=you@pitt.edu,PASSWORD=Test-Pass-2026! --query AuthenticationResult.AccessToken --output text

# Submit a prompt (promptId must be a 26-character ULID; change the last character for each test)
$body = '{"promptId":"01JD8X4K9QZ7Y6W5V4T3S2R1P1","text":"Summarize this paragraph in two sentences.","preference":"cheapest"}'
Invoke-RestMethod -Method Post -Uri "$api/prompts" -Headers @{ Authorization = "Bearer $token" } -ContentType "application/json" -Body $body

# Check the Router log
aws logs tail /aws/lambda/promptpilot-router --since 5m
```

In the log, look for `"hasUserSub": true` and then `"event": "recommended"`. Then read it back:

```powershell
Invoke-RestMethod -Uri "$api/prompts/01JD8X4K9QZ7Y6W5V4T3S2R1P1" -Headers @{ Authorization = "Bearer $token" }
```

You should see `status: RECOMMENDED` and a recommendation for `nemotron-nano-9b-v2`.

**If the log shows `"hasUserSub": false`** (or the message is dropped for a missing userSub), the attribute mapping isn't filling in the claim. Options, in order: check the integration in the API Gateway console for how the `MessageAttributes` value was saved; switch the two write routes to a REST API with a VTL mapping template; or put a small Lambda in front of SQS for writes only. Tell the team before choosing.

## Step F: Frontend

Logan follows `frontend/README.md` to create the Vite app, copy in the starter, and run it locally against the deployed API. Then **Actions → deploy-frontend → Run workflow**, and open `https://<cloudfront_domain>`.

## Done when

- [ ] `ci` passes on `main`
- [ ] Step E shows `hasUserSub: true` and a `RECOMMENDED` prompt
- [ ] A new user can sign up in the browser (CloudFront URL), submit a prompt, and see the recommendation
- [ ] A second user's history is empty, and opening the first user's prompt returns "Not found"

After that, turn on the push triggers in `deploy-router.yml` and `deploy-frontend.yml` (the commented lines at the top), and Phase 2 (the agent) can start.

---

## Notes

- **Cost:** everything here is pay-per-use except CloudFront and S3, which cost cents at this scale. No Bedrock calls happen yet.
- **Teardown:** `terraform destroy` removes it all (ECR and the site bucket are set to delete even when not empty).
- **`USER_PASSWORD_AUTH`** is enabled on the Cognito client only so Step E can get a token from the CLI. The web app uses SRP. You can remove it before the demo.
- **The Router ignores RUN messages** until Phase 3; it logs and drops them.
