# Local setup

Everything machine- or person-specific (workspace URL, login profile, API keys) stays **out of git**. The repo only has placeholders.

## What lives where
| Thing | Where | In git? |
|---|---|---|
| Databricks workspace URL + login token | `~/.databrickscfg` (created by `databricks auth login`; tokens in the OS keyring) | No |
| Which Databricks profile this repo uses | `.env` → `DATABRICKS_CONFIG_PROFILE` | No (`.env` is gitignored) |
| API keys for the producer (Finnhub, Reddit) | `.env` | No |
| API keys for Databricks Jobs | Databricks secret scope `signalforge` (planned, Step 3) | No |
| Placeholder list of variables | `.env.example` | Yes |

## First-time setup
1. Install the [Databricks CLI](https://docs.databricks.com/dev-tools/cli/install.html) and [uv](https://docs.astral.sh/uv/). uv installs the right Python (3.11, matching Databricks serverless) by itself.
2. Log in to your workspace (opens a browser):
   ```bash
   databricks auth login --host https://<your-workspace>.cloud.databricks.com --profile <name>
   ```
3. Create `.env` from the template and fill it in:
   ```bash
   cp .env.example .env
   ```
4. Create the virtual environment (`.venv/`, from `uv.lock`) and run the tests:
   ```bash
   uv sync
   uv run pytest
   ```

## Deploy and run
`databricks.yml` doesn't name a workspace, so tell the CLI which profile to use, either with `-p` or by exporting `DATABRICKS_CONFIG_PROFILE`:

```bash
databricks bundle validate -t dev -p <name>
databricks bundle deploy   -t dev -p <name>
databricks bundle run setup          -t dev -p <name>   # once per environment: catalog, schemas, volume, tables
databricks bundle run yfinance_daily -t dev -p <name>   # the daily job
```

If `DATABRICKS_HOST` or `DATABRICKS_TOKEN` are set in your environment, they take priority over the profile. Unset them first, or the bundle may deploy to a different workspace.

## Adding secrets for Jobs (from Step 3)
```bash
databricks secrets create-scope signalforge -p <name>
databricks secrets put-secret signalforge finnhub_api_key -p <name>
```
Jobs read them with `dbutils.secrets.get("signalforge", "finnhub_api_key")`. Never print a secret or pass it as a job parameter.
