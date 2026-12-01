# Frontend (Owner: Logan. Plan: Steps 1.7 and 3.2)

Vite + React app, signed in with Cognito through Amplify. Deployed to the private S3 site bucket behind CloudFront by the **deploy-frontend** workflow.

## First-time setup (already done once; repeat only on a fresh clone)

Run everything from **this `frontend` folder**, never the repo root.

```powershell
cd frontend
npm create vite@latest . -- --template react
```

Answer the prompts:

| Prompt | Answer |
|---|---|
| Current directory is not empty | **Ignore files and continue** (only safe inside `frontend`) |
| Framework / variant | React / JavaScript |
| Linter | ESLint |
| Add Vite DevTools | No |

Vite may install packages and start a dev server on its own; press `Ctrl+C` to stop it. Then:

```powershell
npm install aws-amplify @aws-amplify/ui-react ulid
Copy-Item starter\src\* src\ -Force
Remove-Item src\App.css, src\index.css -ErrorAction SilentlyContinue
git checkout -- README.md
```

On a fresh clone where the app already exists, just run `npm ci`.

## Configure for local development

Create `.env.local` (git-ignored) straight from the Terraform outputs:

```powershell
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
Get-Content .env.local
```

The pool ID should look like `us-east-1_AbC123xyZ`. An error like `https://cognito-idp.<cognito... is not a valid URL` means a placeholder was left in the file.

## Run locally

```powershell
npm run dev
```

Open http://localhost:5173. Vite reads `.env.local` only at startup, so restart after editing it. The API allows requests from this address and from the CloudFront domain.

## Deploy

Merging changes under `frontend/` to `main` runs **deploy-frontend** automatically (or run it by hand from the Actions tab). It needs six repository **variables** (Settings → Secrets and variables → Actions → **Variables** tab, not Secrets): `AWS_DEPLOY_ROLE_ARN`, `API_URL`, `COGNITO_USER_POOL_ID`, `COGNITO_CLIENT_ID`, `SITE_BUCKET`, `CLOUDFRONT_DISTRIBUTION_ID`. An error like `Invalid bucket name ""` means one is missing or was added as a secret.

The site is at `https://<cloudfront_domain>` (`terraform output -raw cloudfront_domain` in `infra`). After a deploy, hard refresh with `Ctrl+Shift+R` if you still see the old version.

Commit `package-lock.json` (CI uses `npm ci`). Never commit `.env.local` or `node_modules`.

## Sign-up emails

Cognito emails a 6-digit code from `no-reply@verificationemail.com`; check spam. The built-in sender allows about 50 emails a day. Plus addresses (`you+demo1@pitt.edu`) work as separate accounts. To skip the email for a test account:

```powershell
aws cognito-idp admin-confirm-sign-up --user-pool-id <pool id> --username <email>
```

## What the app does now

Sign up / sign in, submit a prompt with a preference, poll `GET /prompts/{id}` every 2 seconds (a 404 in the first 15 seconds shows as "Queued"), show the rule-based recommendation, and list history. Phase 3 adds the agent-steps panel, run buttons, and run results.
