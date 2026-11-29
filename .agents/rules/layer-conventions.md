# Layer conventions — which logic goes in which layer

**Where does this logic go?** Rules for sources and for the `clean`, `prep` and `report` models. Cite a rule by its ID (`L5`).

See also: [naming-conventions.md](naming-conventions.md) (how to name and type), [sql-conventions.md](sql-conventions.md) (how to write the SQL).

## At a glance

| Operation | clean | prep | report | Rule |
| :--- | :---: | :---: | :---: | :--- |
| Rename columns | ✅ | ❌ | ❌ | L3 |
| Cast types, normalize values (`trimBoth`, case, `''` → `NULL`, enums) | ✅ | ❌ | ❌ | L4 |
| Deduplicate, drop invalid rows, keep a row's latest version | ✅ | ❌ | ❌ | L5 |
| Extract attributes from a JSON payload | ✅ | ❌ | ❌ | L6 |
| Join the main object to an auxiliary object (grain unchanged) | ✅ | ✅ | ✅ | L7 |
| Join business objects, reusable logic | ❌ | ✅ | only if useful to that one report | L8 |
| Business filters, website-specific rankings and windows | ❌ | ❌ | ✅ | L8 |
| Placeholder labels for missing values (`'UNKNOWN'`) | ❌ | ❌ | ✅ | L9 |

---

## 1. Sources

### L1 — Raw tables belong to Dagster, models read them through `source()`

`raw` tables are created by `db/clickhouse/init.sql` and filled by the Dagster ingestion assets; dbt never writes to them. Every raw table a model reads is declared in `dbt/models/sources.yml` (S1).

---

## 2. Clean

### L2 — Inspect the source before writing the model

Read the table's schema (`DESCRIBE raw.<table>`) and a sample of payloads on the prod ClickHouse, filtered on a few `steam_app_id`s. Steam payloads vary by game type and age: sample a recent game, an old one and a DLC.

### L3 — Rename columns in `clean`, never downstream

No pure renaming (`col AS other_name` with no transformation) in `prep` or `report`: a column keeps the same name from `clean` to `report`.

Why: a name that changes between layers forces the reader to open the SQL to follow a column.

### L4 — Cast types and normalize values in `clean`, never downstream

`trimBoth`, `lower` / `upper`, empty string to `NULL`, enum normalization (N21) and type casts happen in `clean`. `prep` and `report` read values that are already clean.

❌ in prep or report: `lower(language)`, `nullIf(trimBoth(x), '')`

Why: done once, normalization also serves the website's queries and avoids repeating the code in every downstream model. Only add the normalizations the data requires (S15).

### L5 — Deduplicate and correct raw data in `clean`

Any correction of raw data (deduplication, filtering out invalid rows, keeping a review's latest version) belongs in `clean`: `LIMIT 1 BY`, `argMax`, or a `ReplacingMergeTree` engine for an append-only model like `steam_review`. Check on the data that the deduplication key identifies a single entity: two legitimate rows must not share it.

Why: a deduplication done in prep leaves duplicates visible in clean, and too broad a key drops valid rows.

### L6 — No JSON extraction after `clean`

The clean model extracts and types the useful attributes of a JSON payload, each in its own `snake_case` column (S14). Flatten objects into columns; for arrays, keep a typed `Array(…)` or normalize them into a one-to-many model. `prep` and `report` never read a JSON column: a missing attribute is first added to the clean model.

❌ in prep or report: `JSONExtractString(payload, 'headline')`
✅ in clean: `JSONExtractString(payload, 'headline') AS headline`

Adding a column to the incremental `clean.steam_review` requires a full refresh of that model (hours on prod, see AGENTS.md): say so in the PR description.

### L7 — A join adds an auxiliary object without widening the main object's scope

Joining the main object to an auxiliary object is allowed in every layer, with a 1-1 or n-1 cardinality (one or several rows of the main object for one row of the auxiliary): the grain stays that of the main object. The join completes the main object's own attributes; in `clean`, it does not bring in another business object's data.

✅ the review count of each Steam edition, read in `clean.igdb_game` to keep the most reviewed one
❌ a game's review totals added to `clean.game_detail` → `prep`

---

## 3. Prep and report

### L8 — `prep` holds the reusable building blocks; `report` filters, aggregates and presents

Joins and reusable logic live in `prep`, with no business filter. A `report` model only filters, aggregates and shapes data for the website: if it contains a join or a transformation useful elsewhere, move it down to `prep`.

Why: a filter-free prep block serves every report; the same logic written in a report has to be copied into the next one.

### L9 — A missing value is `NULL`

In `clean` and `prep`, never an empty string or a sentinel value (`'UNKNOWN'`, `0` for an unknown date). Placeholder labels are set in `report`, or by the website. Exception: amounts and counts are `0` (N22).

Why: `ifNull`, `coalesce` and `IS NULL` handle `NULL` natively, and a different treatment in each model complicates the reports.

---

## 4. Model design (all layers)

### L10 — One grain per model

All rows of a model have the same grain: do not union a source with one row per review and a source with one row per game. The model must be usable without a mandatory filter.

Why: a mixed grain distorts any total computed over the whole table.

### L11 — Measures add up without a filter

In a `prep` or `report` model, every amount or count can be summed over all rows: no double counting between rows, no unit value in an aggregated model, no distinct count (`nb_reviewers`) exposed in a daily aggregate. Ratios (`pct_`) are the exception: recompute them from the summed counts.

Why: consumers aggregate without reading the documentation.

### L12 — The main table first, then `LEFT JOIN`s

The fact table carries the model and enrichments come in through `LEFT JOIN`. An `INNER JOIN` that drops rows must be intentional and commented. Join on the smallest sufficient key.

The profile sets `join_use_nulls = 1`: an unmatched `LEFT JOIN` gives `NULL`, not ClickHouse's default `0` or `''`. Do not override it in a model.

Why: making a game depend on the existence of an enrichment makes it silently disappear.

### L13 — Materialization and sort key follow the reads

1. `table` by default: the whole project is rebuilt every night.
2. `incremental` (`append` on a `ReplacingMergeTree`) only when a rebuild no longer fits in the nightly run, like `clean.steam_review`.
3. No `view`: the website reads every table many times a day.

`order_by` starts with the key the readers filter on, usually `steam_app_id`, then the column they sort or range on (`(steam_app_id, creation_date)`).

Why: on a single small VPS, a table sorted by game serves a game page in milliseconds; any other sort key scans the whole table.
