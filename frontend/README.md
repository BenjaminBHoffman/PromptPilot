# Frontend (Owner: Logan. Plan: Steps 1.7 and 3.2)

## Create the app

From the repo root:

```powershell
cd frontend
npm create vite@latest . -- --template react
npm install
npm install aws-amplify @aws-amplify/ui-react ulid
```

If Vite asks about the existing files in this folder, choose to ignore them (keep `README.md` and `starter/`).

Then copy the starter code over Vite's defaults:

```powershell
Copy-Item starter\src\* src\ -Force
Remove-Item src\App.css, src\index.css -ErrorAction SilentlyContinue
```

## Configure

Create `frontend/.env.local` (git-ignored) with the values from `terraform output` in `infra/`:

```
VITE_API_URL=<api_url>
VITE_USER_POOL_ID=<cognito_user_pool_id>
VITE_USER_POOL_CLIENT_ID=<cognito_client_id>
```

## Run locally

```powershell
npm run dev
```

Open http://localhost:5173. The API allows requests from this address and from the CloudFront domain.

## Deploy

`npm run build` writes to `dist/`. The **deploy-frontend** workflow builds with the repository variables and syncs `dist/` to the site bucket.

## What the starter does

Sign up / sign in (Amplify Authenticator), submit a prompt with a preference, poll `GET /prompts/{id}` every 2 seconds (a 404 in the first 15 seconds shows as "Queued"), show the recommendation, and list history. Phase 3 adds the agent-steps panel, run buttons, and run results.
