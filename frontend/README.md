# Frontend (Owner: Logan. Plan: Steps 1.7 and 3.2)

Create the app in this folder with Vite:

```powershell
cd frontend
npm create vite@latest . -- --template react
npm install
npm install aws-amplify
```

Pages: login/sign-up, new prompt (generates a ULID in the browser), prompt detail (polls `GET /prompts/{id}` every 2 seconds and shows a 404 in the first few seconds as "Queued"), and history.

`npm run build` writes to `dist/`, which the deploy-frontend workflow syncs to the site bucket.
