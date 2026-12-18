# SQL conventions — how to write SQL

**How should it be written?** Applies to every dbt model, macro, test and analysis. The engine is ClickHouse (26.8), not ANSI SQL: its idiomatic form comes first. Simplicity first: the simplest SQL that works, no premature abstraction, no deep nesting. Cite a rule by its ID (`S5`).

See also: [naming-conventions.md](naming-conventions.md) (how to name and type), [layer-conventions.md](layer-conventions.md) (which logic in which layer).

---

## 1. Structure

### S1 — Always `{{ ref() }}` and `{{ source() }}`

Never hardcode a table name (`clean.steam_review`, `raw.steam_game_details`) in a model. Tables under `raw` are declared in `dbt/models/sources.yml`.

### S2 — One CTE per major step, not per operation

CTE order: *logic* → *final `SELECT`*. Read `{{ ref() }}` and `{{ source() }}` directly where they are used: no pass-through CTE that only selects from them. Each major transformation step gets its own CTE; a single operation does not.

Create a CTE when the step:
- changes the grain (aggregation, `ARRAY JOIN`);
- assembles data (join, union);
- is read by at least two other CTEs;
- computes a column reused several times in the next step.

Otherwise, merge it into the neighbouring CTE:
- an added column is computed in the `SELECT` that uses it;
- a deduplication (`LIMIT 1 BY`, `QUALIFY`) is written in the step's `SELECT`;
- a total comes from an aggregation, not from a window followed by `any()`;
- a CTE that only copies columns, or repeats a join done further down, is removed.

Test: the list of CTE names tells the model's story. A CTE named after an operation (`with_id`, `logic`, `base`) rather than a result (`reviews_by_language`) should be merged.

Why: too many CTEs make the code verbose and harder to read.

### S3 — CTEs, not subqueries

No `SELECT` nested in a `FROM`: use a CTE, or do everything in a single `SELECT`.

Exception: a filter list read only by an `IN (…)` is written as a subquery, not a CTE.

✅ `AND app_id IN (SELECT g.steam_app_id FROM {{ ref('game_detail') }} AS g WHERE g.app_type = 'DLC')`

### S4 — Name CTEs and aliases after their content

A CTE's name gives its scope and subject: `deduped_events`, not ~~`deduped`~~. A table alias reflects the grain of its rows: `events` or `e` for event rows, not ~~`games`~~ or ~~`g`~~.

Why: reading `games.nb_votes_up` when it is a single event's vote count is misleading.

---

## 2. ClickHouse idioms

### S5 — Always `GROUP BY ALL`

❌ `GROUP BY app_id, language` · `GROUP BY 1, 2`
✅ `GROUP BY ALL`

Why: an explicit list silently changes the grain when a column is added to the `SELECT`.

### S6 — Unions match by position

ClickHouse has no `UNION ALL BY NAME`: branches are matched by position. Every branch lists the same columns, in the same order, with the same aliases, and casts its literals and `NULL`s to the column's type.

❌ `SELECT 'WEEK', latest - 6 … UNION ALL SELECT 'MONTH' AS window_name, …`
✅ `SELECT 'WEEK' AS window_name, latest - 6 AS starts_on … UNION ALL SELECT 'MONTH' AS window_name, latest - 29 AS starts_on …`

Why: a misaligned branch does not fail, it shifts values into the wrong column.

### S7 — Union first, transform once

When several sources share the same schema, union them first (adding a discriminating column if needed, like `'PLAYSTATION' AS platform`), then apply the transformations once on the union.

### S8 — Propagate columns with `*`

To keep all of a CTE's columns and add a few, write `r.*, l.language_name` rather than copying the list, even if some columns are dropped downstream. Use `* EXCEPT (col)` to drop one; to rewrite one, drop it and recompute it next to the `*` (sqlfluff can't parse `* REPLACE`).

### S9 — Identifiers and functions are case-sensitive

ClickHouse identifiers and JSON keys are case-sensitive: write a source column or key exactly as it is stored. Functions keep their documented case (`countIf`, `argMax`, `toStartOfMonth`), keywords are uppercase, and everything exposed by `clean` is snake_case.

### S10 — The latest value with `argMax`, never `any`

❌ `any(name)` · `anyLast(name)` · `groupArray(name)[1]` after an `ORDER BY`
✅ `argMax(name, updated_at)`

`any` and `anyLast` are forbidden when values can differ: the result must be identical on every run. For a whole row, `ORDER BY … LIMIT 1 BY key`.

- Break ties with a stable key: `argMax(name, (updated_at, id))`, and the same key at the end of the `ORDER BY` before a `LIMIT 1 BY`.
- `argMax` skips `NULL` values: to keep a latest value that is `NULL`, wrap it in a tuple, `argMax(tuple(name), updated_at).1`.

### S11 — Categorical labels in `UPPER_SNAKE_CASE`

A label exposed as an enum (N20) is normalized in `clean`:

❌ `replaceAll(upper(game_type), ' ', '_')` (`Pack / Addon` → `PACK_/_ADDON`)
✅ `replaceRegexpAll(upper(game_type), '[^A-Z0-9]+', '_')` (`PACK_ADDON`)

A code mapping is written with `multiIf(type = 0, 'GAME', …, 'OTHER')`. Check whether the website filters on the old labels before renaming one.

### S12 — Natural keys first, `generate_surrogate_key` otherwise

Steam and IGDB provide stable keys (`app_id`, `recommendation_id`, `gid`, `igdb_id`): use them. When a technical key is really needed:

❌ `lower(hex(MD5(concat(toString(app_id), '|', language))))`
✅ `{{ dbt_utils.generate_surrogate_key(['app_id', 'language']) }} AS game_language_id`

Name it `<object>_id` (not `_key`) and create it in `clean`.

Why: the macro handles null columns and stays consistent with the other identifiers.

### S13 — Dates and timestamps: the simplest expression

The server and the data are in UTC (`deploy/clickhouse/config.d/steam.xml`).

❌ `toDate(toTimeZone(ts, 'UTC'))` · `parseDateTimeBestEffort(toString(ts))` · `ORDER BY toDateTime(updated) DESC`
✅ `toDate(ts)` · `ORDER BY updated DESC` · `toDateTime(rtime_created, 'UTC')`

Converting a Unix timestamp with an explicit `'UTC'` is the exception: it fixes the column type to `DateTime('UTC')`, whatever the server's timezone.

Why: a visible conversion suggests a timezone change.

### S14 — Extract JSON as `Nullable`, then `coalesce`

Without a `Nullable(T)` type, `JSONExtract` and `JSONExtractString` return `0` or `''` for a missing key, and a fallback never triggers.

❌ `coalesce(JSONExtractInt(payload, 'a'), JSONExtractInt(payload, 'b'))`
✅ `coalesce(JSONExtract(payload, 'a', 'Nullable(Int64)'), JSONExtract(payload, 'b', 'Nullable(Int64)'))`

`nullIf(JSONExtractString(payload, 'name'), '')` is only justified if Steam really sends empty strings (S15).

---

## 3. Simplicity and comments

### S15 — No defensive transformation without evidence in the data

No `coalesce`, `ifNull`, `nullIf`, `trimBoth`, `to*OrNull`, `to*OrZero`, `if` or `multiIf` "just in case", whatever the layer.

1. Profile first, on the whole table (not on a sample), on the prod ClickHouse (VPS, `ssh steam`), never on a local database: `countIf(col = '')`, `countIf(col IS NULL)`, `countIf(col != trimBoth(col))`, `countIf(toDecimal64OrNull(col, 2) IS NULL AND col IS NOT NULL)`.
2. The case exists → keep the transformation, in `clean` (not in `prep`), with a short SQL comment saying why (`-- Steam only sends this key when it is true`).
3. The case does not exist → write the simple expression, and add a `not_null` / `accepted_values` test if the assumption matters downstream.

Two ClickHouse traps:
- a non-`Nullable` column is never `NULL`: an `ifNull` on it is dead code;
- dividing by zero does not fail, it returns `inf` or `nan`: `x / nullIf(y, 0)` is needed when `y` can actually be zero.

Do not change a type without a reason, and remove redundant transformations.

❌ `ifNull(toDecimal64OrNull(nullIf(price, ''), 2), 0)` when `price` is never empty or null
✅ `toDecimal64(price, 2)`

Why: a `coalesce` tells the reader the column can be null. If that is false, the code is harder to understand and maintain.

### S16 — Comment what is not obvious, and nothing else

No comment that restates the code, and no history of the fix being made. Add a short comment (three lines at most) for:
- a hardcoded filter (IDs, versions, dates);
- a magic number (`latest - 6`, a threshold);
- a complex string transformation (regex, `replaceRegexpAll`);
- an unusual config (`order_by`, `settings`, a tag);
- a temporary workaround, with its reason;
- the business scope of a filter on a status or type.

Comment each relevant CTE, rather than in a header block. The same applies to dbt `.yml` descriptions.

### S17 — Linters don't dictate the code

When sqlfluff flags correct, idiomatic ClickHouse (`LIMIT 1 BY`, `ifNull`, a lambda), keep the code: add a local `-- noqa: <rule>`, or exclude the rule in `.sqlfluff` if the case is general.

❌ Replacing `LIMIT 1 BY` with `row_number()` + filter to silence a rule
✅ `quantileExactInclusive(0.5)(author_playtime_forever_minutes)  -- noqa: LT01`

### S18 — Justify a deliberate exception to a convention

When a model deliberately departs from a rule, explain it in a SQL comment that cites the rule's ID, so the remark doesn't come back at every review. If the exception is general, update this file in the same PR.

✅ `-- exception S10: every row of the group carries the same name`
