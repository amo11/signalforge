# CI/CD

```
PR into main      →  CI: uv sync --locked → pytest → databricks bundle validate -t prod
merge to main     →  CI again → databricks bundle deploy -t prod → bundle run setup -t prod → deploy again
                     → bundle run genie_benchmarks -t prod
```

| Workflow | Trigger | What it does |
|---|---|---|
| `.github/workflows/ci.yml` | PR into `main`, manual, or called by deploy | **test**: installs the locked env with uv and runs the unit tests. **validate**: checks the bundle's `prod` target against the workspace. |
| `.github/workflows/deploy.yml` | push to `main` (i.e. a merge), manual | Re-runs CI, then deploys jobs + code to the `prod` target and runs the idempotent `setup` job so any new tables exist, deploys again (Genie only accepts tables that exist, so a space that gains a table updates on this second deploy), then the Genie benchmarks (fails below 80% accuracy, so a change that makes the agent worse shows up red). Deploys are queued, never run in parallel. |

Steps skip themselves when the files they need (`pyproject.toml`, `databricks.yml`) don't exist yet.

## How GitHub logs in to Databricks
- A Databricks **service principal**, `signalforge-cicd`, does every deploy (not a person).
- Its OAuth credentials live only in the GitHub **environment `prod`** as secrets: `DATABRICKS_HOST`, `DATABRICKS_CLIENT_ID`, `DATABRICKS_CLIENT_SECRET`. Nothing is in git.
- The Databricks CLI picks those env vars up automatically (OAuth machine-to-machine).
- One-time admin setup for the principal: entitlements **`workspace-access`** (deploy files and jobs) and **`databricks-sql-access`** (look up the SQL warehouse, create the Genie space, run its benchmarks), plus `CREATE CATALOG` on the metastore.

## Data in prod
CD deploys **code and job definitions**, not data. The prod jobs write their own data into the prod catalog on their schedule (or a manual backfill run). Dev data is never copied to prod.

## Rotating the secret
Create a new OAuth secret for `signalforge-cicd` in the workspace (Settings → Identity and access → Service principals → Secrets), update `DATABRICKS_CLIENT_SECRET` in the GitHub `prod` environment, then delete the old secret.
