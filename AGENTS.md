# AGENTS.md

Instructions for AI agents (Claude Code, Codex, Cursor, Copilot, …) working in this repo.
Humans: start with [README.md](README.md).

## What this is
SignalForge is an agentic Databricks lakehouse: daily market data (yfinance) lands in Unity Catalog as
ds-partitioned tables, with social signals, AI enrichment and a Genie agent on the roadmap.
Code is a Databricks Asset Bundle (`databricks.yml`, `resources/*.yml`) plus Python in `src/`.

## Where to look first
| You need | Read |
|---|---|
| What each table and column means, units, keys, caveats, example SQL | [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md) (generated) |
| The source of truth for that metadata | `contracts/<schema>/<table>.yml` |
| Governed measures (metric views) | `metric_views/<name>.yml` → `metrics.*` in Unity Catalog |
| How to query and analyze the data | `notebooks/explore_signalforge.py` |
| Architecture, jobs, fault tolerance, dev vs prod | [README.md](README.md) |
| CI/CD and prod deploys | [docs/CICD.md](docs/CICD.md) |
| Local setup (login, `.env`) | [SETUP.md](SETUP.md) |

Catalogs: `signalforge_dev` (developer) and `signalforge_prod` (CI/CD only). Schemas: `ref`,
`bronze`, `silver`, `gold`, `metrics` (metric views), `quarantine`, `ops`.

## Data rules (do not break)
- **Every table is `PARTITIONED BY (ds)`**, `ds` a STRING `YYYY-MM-DD` in America/New_York.
- **`ds` means different things per table**: trading date for prices, snapshot (run) date for
  consensus analyst tables, the date the firm published for `firm_actions` (can be a weekend), run
  date for `ops.ingest_log`. Check the contract before joining.
- **Writes replace whole ds partitions** (`INSERT … REPLACE WHERE ds …`): bronze through
  `RunContext.replace_partitions`, silver and gold in `common/build.py`. Never MERGE or plain-append data
  tables; only the `ops` logs (`ingest_log`, `dq_results`, `genie_eval_results`) are append-only.
- Check failures **before** writing; failed tickers keep their rows (`keep=`). See README → Fault tolerance.
- Daily jobs never create objects. DDL lives in `sources/<name>/tables.py`,
  `silver/tables.py`, `gold/tables.py` or `setup/shared_tables.py` (all listed in `setup/registry.py`) and is
  applied by the one-time `setup` job.
- **For a number that a metric view defines** (returns over a period, win rate, A/D ratio, target
  revisions), query the `metrics.*` view with `MEASURE(<name>)` and `GROUP BY` instead of re-deriving it.
- **Two kinds of analyst data, never mixed in one number**: the consensus (`analyst_targets`,
  `analyst_consensus`, `ticker_daily`, `analyst_events`) and each firm's own actions (`firm_actions`).
  Firm targets are not split-adjusted (`target_direction = split_adjusted` marks a split).
- **Answer questions from gold first** (`gold.ticker_daily`, `gold.analyst_events`, `gold.market_daily`), then silver. Never bronze for analysis.
- **Gold joins analyst data as of each trading day** (latest snapshot on or before ds); never join a later snapshot (look-ahead). `fail` rules enforce it.
- **Data quality rules live in the contracts** (`quality:`): `quarantine` rules run on source rows
  (failures go to `quarantine.silver_rejects` with the rule name), `warn` and `fail` rules on output
  rows. Every rule's counts land in `ops.dq_results`; a quarantine rule rejecting > 20% of rows or
  any `fail` failure stops that table's write.
- Silver and gold rebuild from the earliest source ds that changed (change detection on the source
  timestamp vs `_built_ts`, plus secondary inputs), so dependent later partitions stay correct.

## Adding or changing a table
1. DDL (structure only, no comments) in `tables.py` / `shared_tables.py`, registered in `setup/registry.py`.
2. A contract in `contracts/<schema>/<table>.yml`: description, grain, `ds`, refresh, source,
   primary key, tags (`layer`, `domain`, `source`, `refresh`, `contains_pii`), **every column**
   with description and unit, caveats, joins, at least one example question with SQL.
   Silver tables also need `quality:` rules (at least one `quarantine` rule) and a spec in `silver/specs.py`;
   gold tables need `quality:` rules (usually `fail`/`warn`) and a spec in `gold/specs.py`, listed after the
   gold tables they read.
3. Regenerate the dictionary: `uv run python src/signalforge/metadata/dictionary.py`.
4. `uv run pytest`. CI fails if a contract is missing, incomplete, disagrees with the DDL, or
   the dictionary is stale.

## Adding or changing a metric view
One file per view in `metric_views/<name>.yml`: `view: metrics.<name>`, `tags`, `caveats`, `cannot_answer`
(questions that look in scope but aren't), at least six `example_questions` that use `MEASURE()`, and `definition:` (native metric view YAML, `version: 1.1`,
sources written as `${catalog}.<schema>.<table>`). Every dimension and measure needs `comment` and
`display_name`; add `synonyms` for the words people use. Build on gold (joins to `ref` are fine).
Caveats and `cannot_answer` are appended to the view's Unity Catalog comment (max 1000 chars in total).
Regenerate the dictionary and run the tests; `setup` creates the view and evaluates every measure.
- **If a question is in a view's `cannot_answer`, say so** instead of approximating it from other data.

## Changing the Genie space
Edit `genie/space.yml` (tables, instructions, sample questions, benchmarks), never the generated
`resources/genie.space.yml`; regenerate it with `uv run python src/signalforge/genie/space.py`.
Example SQL comes from the contracts and metric views, so improve those to teach Genie a query.
Benchmarks must be phrased differently from every example and test what the question asks, nothing
more. Deploy to dev and run `databricks bundle run genie_benchmarks -t dev -p <profile>` before a PR;
results land in `ops.genie_eval_results`. If Genie misses, check whether the benchmark is wrong
before changing the instructions.

## Adding a source
`src/signalforge/sources/<name>/{fetch.py, tables.py, job.py}` + `resources/<name>.job.yml` +
contracts for its tables. `fetch.py` stays pure Python (no Spark) so it can be unit-tested.

## Commands
```bash
uv sync && uv run pytest                                   # tests (Python 3.11, no Spark needed)
uv run python src/signalforge/metadata/dictionary.py       # regenerate docs/DATA_DICTIONARY.md
databricks bundle validate -t dev -p <profile>
databricks bundle deploy   -t dev -p <profile>
databricks bundle run setup          -t dev -p <profile>
databricks bundle run yfinance_daily -t dev -p <profile> --params period=7d
databricks bundle run yfinance_daily -t dev -p <profile> --only build_silver,build_gold   # rebuild derived layers
databricks bundle run yfinance_daily -t dev -p <profile> --params full_refresh=true
uv run python src/signalforge/genie/space.py               # regenerate resources/genie.space.yml
databricks bundle run genie_benchmarks -t dev -p <profile> # grade the Genie space
```

## Workflow rules
- Work on a branch and open a **draft PR into `main`**. Never push to or merge into `main`.
- **Never deploy `prod` by hand.** Merging to `main` deploys it via GitHub Actions as a service principal.
- Never commit secrets, workspace URLs, profile names or personal emails. They live in `.env`
  (gitignored), `~/.databrickscfg` and GitHub environment secrets.
- PR descriptions: TL;DR, Index, then sections. Describe only what the PR does.
