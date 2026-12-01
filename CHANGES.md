# Update bundle: end of Phase 1

Extract into the repo root on a branch, review, and merge.

| File | Change |
|---|---|
| `.github/workflows/deploy-router.yml` | Lambda-compatible image build (`--provenance=false --sbom=false`, linux/amd64); debug step removed; **auto-deploy on merges to `main` touching `router/`** |
| `.github/workflows/deploy-frontend.yml` | **Auto-deploy on merges to `main` touching `frontend/`**; header lists the required repository variables |
| `.github/workflows/ci.yml` | Runs on every branch push (not tags), adds a manual run button, cancels superseded runs |
| `infra/variables.tf` | `github_repo` uses GitHub's ID-based OIDC subject (`BenjaminBHoffman@146292726/PromptPilot@1478295272`) |
| `scripts/phase1-smoke-test.ps1` | Handles SQS's non-JSON reply to `POST` and strict mode; 15 checks |
| `frontend/README.md` | Real setup steps (Vite prompts, `.env.local` from Terraform, variables, emails) |
| `README.md` | Current status, deploy table, tests, teardown notes |
| `docs/PromptPilot-implementation-plan.md` | Phase 1 marked deployed; Phase 1 lessons; OIDC subject and outputs in Project facts; Step 1.8 updated |
| `docs/PromptPilot-context-for-Claude.md` | Status, deployed values, new gotchas |
| `docs/PHASE1-GUIDE.md` | Marked done; ID-based subject, image format, variables tab, smoke test and 401 check in Step E |

`infra/ci.tf` is not included: keep your locally formatted version (it already uses the `data` lookup for the OIDC provider).

## Apply

```powershell
git switch main
git pull
git switch -c charlie/phase1-wrapup
Expand-Archive -Path $HOME\Downloads\PromptPilot-phase1-wrapup.zip -DestinationPath . -Force
Remove-Item CHANGES.md
cd infra
terraform fmt -recursive
terraform plan
cd ..
git add -A
git status
git commit -m "Phase 1 wrap-up: auto-deploys, OIDC subject, fixed smoke test, docs"
git push -u origin charlie/phase1-wrapup
```

`terraform plan` should show **No changes** (the role already uses the ID-based subject). Open a pull request and merge once `ci` passes. The merge itself doesn't touch `router/` or `frontend/`, so it won't trigger a deploy.
