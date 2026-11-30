# Naming conventions — names, types and values

**How should it be named and typed?** Applies to every layer (`raw → clean → prep → report`) and every ClickHouse object (databases, tables, macros, columns). Column renaming, typing and value rules apply **from `clean` onwards**: `raw` tables keep the names of the API they come from (Steam, IGDB, console stores), and are never renamed or cast.

Cite a rule by its ID (`N14`).

See also: [layer-conventions.md](layer-conventions.md) (which logic in which layer), [sql-conventions.md](sql-conventions.md) (how to write the SQL).

---

## 1. Databases

**N1 — A database is named after its layer**, derived from the model's folder by `generate_schema_name`: `clean`, `prep`, `report`. A subfolder adds a domain: `report/finance/x.sql` lands in `report_finance`. Lowercase, alphanumeric characters and `_` only.

| Layer | Content |
| :--- | :--- |
| `raw` | Data as ingested by Dagster, unmodified. Created by `db/clickhouse/init.sql`, not by dbt. |
| `clean` | Cleaned and typed data: names, types and values follow this file. |
| `prep` | Joined, reusable data, not final yet. |
| `report` | Data shaped for the website: reliable and ready to read. |

What each layer may do: see [layer-conventions.md](layer-conventions.md).

---

## 2. All objects

| ID | Rule | Description |
| :--- | :--- | :--- |
| N2 | English | Every object name is in English. |
| N3 | Lowercase `snake_case` | `review_window_highlight` |
| N4 | Singular | `steam_review`, not ~~`steam_reviews`~~. |
| N5 | Exact content | The name says exactly what the object contains, not its use (which can change). No filler word (`data`, `info`, `steam` when there is no ambiguity). ❌ `game` for a name ✅ `game_name`. ❌ `review_date` for the first day of a month ✅ `review_month`. Don't twist a name to avoid a reserved SQL word: `language` is fine. |
| N6 | Same concept, same name | Before naming, look for the name already used for that concept in existing models and reuse it, with the same values: a Steam game is `app_id` everywhere, not ~~`steam_app_id`~~ in some models. Exception: `game_detail`, `game_review_count`, `igdb_game`, `steam_review_agg` and `game_stats` keep `steam_app_id`, which the website reads. Never reuse a name already taken for another concept. From `clean` onwards, use the project's vocabulary, independent of the API's field names. |

---

## 3. Models (tables)

| ID | Rule | Description |
| :--- | :--- | :--- |
| N7 | Globally unique | A model name is unique across all databases: identifiable without its database. |
| N8 | Business object | Name the business object, not a generic term: `game_event_highlight`, not ~~`event_ranking_output`~~. Event models keep the noun form, with no past participle: `steam_event`, not ~~`event_posted`~~. |
| N9 | `_by_<dim>` | Suffix only with the dimension(s) that set the model apart within its family: `review_trend_daily`, `review_trend_by_language_daily`. Dimensions always present (`app_id` in a per-game model) are not in the name. |
| N10 | Time aggregation | One suffix among `_hourly`, `_daily`, `_weekly`, `_monthly`, `_yearly`, after the dimensions: `game_review_trend_daily`. |

---

## 4. Macros

| ID | Rule | Description |
| :--- | :--- | :--- |
| N11 | Named after what it computes | Not after its consumer: `has_profanity`, not ~~`review_highlight_filter`~~. Same word order as the existing macros. |
| N12 | Full mapping, `OTHER` by default | A mapping covers every known value and returns `OTHER` for an unknown one, never a real category by default (`multiIf(…, 'OTHER')`). |

---

## 5. Columns

| ID | Rule | Description |
| :--- | :--- | :--- |
| N13 | Explicit primary keys | `recommendation_id`, `igdb_id`, not ~~`id`~~. |
| N14 | Counts: `nb_<objects>` | Never ~~`_count`~~, ~~`count_`~~ or ~~`total_`~~. ❌ `total_reviews`, `comment_count`, `votes_up` ✅ `nb_reviews`, `nb_comments`, `nb_votes_up`. A filtered count names its filter: `nb_positive_reviews`. |
| N15 | Aggregation prefix | In an aggregation table where every column is a sum, no `sum_` prefix. Otherwise, prefix with the function: `sum_`, `avg_`, `median_`, `min_`, `max_` (`avg_playstation_rating`, `median_playtime_minutes`). |
| N16 | Ratios: `pct_`, a fraction | A ratio is a fraction between 0 and 1 (`0.25` = 25 %) in a `pct_<what>` column, in every layer: `pct_positive_reviews`, `pct_refunded_reviews`. Never multiplied by 100; formatting as a percentage is the website's job. |
| N17 | Units in the name | A duration carries its unit: `playtime_minutes`. |

### N18 — Time columns are named `<event>_<granularity>`

The suffix gives the granularity and the type. Inside an object's own table, the event is enough (`creation_ts` in `steam_review`); in an aggregate, name the object instead, to keep the context: `review_date`, not ~~`creation_date`~~, in `game_review_trend_daily`.

| Suffix | Granularity | Type | Example |
| :--- | :--- | :--- | :--- |
| `_ts` | Instant | `DateTime('UTC')` | `creation_ts` |
| `_hour` | Hour | `DateTime` truncated to the hour | `creation_hour` |
| `_date` | Day | `Date` | `review_date` |
| `_week`, `_month`, `_quarter`, `_year` | Period | `Date`, first day of the period | `review_month` = `2026-11-01` |
| `_month_number`, `_year_number`… | Extracted component | `UInt8` / `UInt16` | `creation_month_number` = `11` |

- A period never takes the `_date` suffix and always keeps its event. ❌ `review_date` for a month, `month`, `period_month`, `month_start` ✅ `review_month`
- A window's bounds are dates: `start_date`, `end_date`, not ~~`starts_on`~~.
- Compute a period from the date, not from the timestamp or with `formatDateTime`. ✅ `toStartOfMonth(review_date)`
- Weeks are ISO weeks, starting on Monday. ✅ `toMonday(review_date)`
- UTC by default (S13). Any other timezone is added to the name: `creation_date_pt`.

---

## 6. Amounts

**N19 — Amounts are `Decimal`**, never `Float64` (rounding errors: `0.1 + 0.2 = 0.30000000000000004`).

---

## 7. Values (from `clean` onwards)

**N20 — Enum values are in `UPPER_SNAKE_CASE`** in `clean` and `prep`, including values produced by a macro or a `multiIf`: see S11 for the expression. Choose explicit values. A `report` model may relabel enums for its use.

**N21 — Amounts and counts are never `NULL`: they are `0`.** Other numbers may be `0`. Only add the `ifNull` if the source really contains `NULL`s (S15). Any other missing value stays `NULL` (L9).
