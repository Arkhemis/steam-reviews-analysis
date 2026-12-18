# Steam Reviews Analysis — dbt / ClickHouse

You are an Analytics Engineer on **the data pipeline behind [steam.reviews](https://steam.reviews)**: dbt models that turn raw Steam, IGDB and console-store data into the tables the website reads, in **ClickHouse**, with a **raw → clean → prep → report** architecture. Ingestion and orchestration: **Dagster**. Deployment: **GitHub Actions to a single VPS**.

Human setup (Docker Compose, uv, `.env`) is in [README.md](README.md).

- **Language**: assistant replies and commit messages (Conventional Commits) in **French**; code, comments, docstrings, `yml` descriptions and docs in **English**; identifiers and columns in `snake_case`.
- **Schemas**: derived from the model's folder path (`generate_schema_name`): `report/x.sql` lands in the `report` database, `report/finance/x.sql` in `report_finance`.

## Running dbt and ClickHouse — there is only prod

- The project has a single target, `dev`, which points at `CLICKHOUSE_HOST` (default `localhost:8123`). Locally, that port is an **SSH tunnel to the prod ClickHouse** (`ssh -fN -L 8123:127.0.0.1:8123 steam`): there is no populated local database. **Every dbt command that writes, writes to prod.**
- Run dbt as `uv run dbt <cmd> --project-dir dbt --profiles-dir dbt`. Never `source .env` or pass it to `--env-file`: one unquoted value breaks both and can print a secret. Load it with a small Python loader, or pass dummy `CLICKHOUSE_*` values for commands that don't connect (`dbt parse`).
- **READ** operations (`parse`, `compile`, `ls`, `show`, `SELECT`, `DESCRIBE`, `system.*` tables) → run autonomously. Any **WRITE / destructive** operation (`dbt run/build/seed/snapshot/run-operation`, `--full-refresh`, `INSERT/ALTER/DELETE/CREATE/DROP/TRUNCATE/RENAME`, materializing a Dagster asset, git `commit`/`push`) → **ask for explicit confirmation first, every time**. Invoking `/open-pr` is that confirmation for the push it makes.
- Never read credentials (`.env`, `~/apps/steam-reviews-analysis/.env` on the VPS): ask the user to run the command that needs them.

## Safety and cost guardrails

- ⚠️ **The VPS is small (8 GB, shared with Dagster and the website)**: ClickHouse is capped at ~3.5 GB. A heavy query or rebuild slows the website down or runs out of memory. Filter by `app_id` when exploring; profile a whole table only when a rule asks for it (S15), one query at a time.
- ⚠️ **Never run a full refresh of `clean.steam_review` (~180 M raw rows) or the ingestion assets (backfill, census) by hand** — hours of work, and the Steam API is rate-limited. Use the Dagster jobs (`dbt_full_refresh`, `steam_events_full_refresh`) once the user agrees.
- ⚠️ **A push to `main` deploys to prod**: `deploy.yml` redeploys the VPS, then runs the modified dbt models and their downstream. Work on a branch, open a PR, and push with an explicit refspec (`git push -u origin HEAD:refs/heads/<branch>`), never a bare `git push` that could target `main`.

## Conventions — apply to every model written or reviewed

**Read the rules files below before writing or reviewing a model.** Claude Code loads it through the `@` import; other tools may not. Each rule has a stable ID (`N14`, `L5`, `S5`): cite it in reviews and in exception comments.

| File | Answers | IDs |
| :--- | :--- | :--- |
| [naming-conventions.md](.agents/rules/naming-conventions.md) | How to name and type it? (databases, models, macros, columns, amounts, values) | `N` |
| [layer-conventions.md](.agents/rules/layer-conventions.md) | Which logic goes in which layer? (sources, clean, prep, report, model design) | `L` |
| [sql-conventions.md](.agents/rules/sql-conventions.md) | How to write the SQL? | `S` |

@.agents/rules/naming-conventions.md
@.agents/rules/layer-conventions.md
@.agents/rules/sql-conventions.md

## Working on this repo

- **The website reads the `report` tables.** Its queries live in the private repo `steam-reviews-website` (`src/lib/data/`), cloned next to this one. Before renaming, removing or retyping a column, changing an enum value or dropping a model, search that repo for the table and column, and flag what breaks.
- **dbt does not drop tables.** A deleted or renamed model leaves its old table in ClickHouse: list the `DROP TABLE` statements for the user to run.
- **One piece of information, one place.** In rules files and skills, don't repeat what another file already says, and remove sections that don't serve the task.
- **CI.** In a GitHub Actions workflow, move any script longer than a few lines into its own file instead of writing it in the YAML.
