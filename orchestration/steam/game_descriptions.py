import itertools
import time
from typing import Any

from dagster import (
    AssetExecutionContext,
    Config,
    MaterializeResult,
    MetadataValue,
    asset,
)
from pydantic import Field

from orchestration.clickhouse import ClickHouseResource
from orchestration.steam.resources import SteamResource

DESCRIPTIONS_BATCH_SIZE = 200

# Games missing a language first, then the night's slice of the cycle:
# app_id % cycle_days = day number % cycle_days, so each game comes back every
# cycle_days nights and every night carries the same load. A game whose oldest
# description is older than a cycle (failed batch) is taken back on the next run.
# type 0 = game, success 1 = page still on the store.
SELECT_APPS_SQL = """
WITH
fetched_apps AS (
    SELECT app_id
    FROM steam_game_descriptions
    WHERE language IN {languages:Array(String)}
    GROUP BY ALL
    HAVING count() = length({languages:Array(String)})
),

overdue_apps AS (
    SELECT app_id
    FROM steam_game_descriptions
    WHERE language IN {languages:Array(String)}
    GROUP BY ALL
    HAVING toDate(min(loaded_at)) <= today() - {cycle_days:UInt32}
)

SELECT app_id
FROM steam_game_details
WHERE
    JSONExtract(payload, 'type', 'Nullable(Int64)') = 0
    AND JSONExtract(payload, 'success', 'Nullable(Int64)') = 1
    AND (
        app_id NOT IN fetched_apps
        OR app_id % {cycle_days:UInt32} = toRelativeDayNum(today()) % {cycle_days:UInt32}
        OR app_id IN overdue_apps
    )
ORDER BY app_id IN fetched_apps, app_id
"""


class SteamGameDescriptionsConfig(Config):
    # Steam language codes, as in the reviews' `language`.
    languages: list[str] = Field(default_factory=lambda: ["english", "french"])
    cycle_days: int = 30


def description_rows(
    app_ids: list[int], language: str, items: list[dict[str, Any]]
) -> list[tuple[int, str, str | None]]:
    """A NULL description marks a page without one, so it waits for the next refresh."""
    descriptions = {
        item["id"]: item.get("full_description_bbcode") or None for item in items
    }
    return [(app_id, language, descriptions.get(app_id)) for app_id in app_ids]


@asset(
    group_name="ingest",
    deps=["steam_game_details"],
    description=(
        '"About This Game" text (BBCode) of the games on the store, one row per '
        "game and language -> raw.steam_game_descriptions. Steam answers in "
        "English when a game has no translation. Missing descriptions first, "
        "then one slice of games per night, each coming back every cycle_days nights. "
        "A game's languages are fetched and written together."
    ),
)
def steam_game_descriptions(
    context: AssetExecutionContext,
    config: SteamGameDescriptionsConfig,
    steam: SteamResource,
    clickhouse: ClickHouseResource,
) -> MaterializeResult:
    # English is always fetched: the model spots Steam's English fallback with it.
    languages = ["english", *(lang for lang in config.languages if lang != "english")]
    app_ids = [
        row["app_id"]
        for row in clickhouse.query(
            SELECT_APPS_SQL,
            {"languages": languages, "cycle_days": config.cycle_days},
        )
    ]
    total = len(app_ids)
    context.log.info(
        f"Descriptions of {total} games in {', '.join(languages)} "
        f"(batches of {DESCRIPTIONS_BATCH_SIZE})"
    )

    scanned = 0
    missing = 0
    batches_failed = 0
    start = time.monotonic()

    for batch in itertools.batched(app_ids, DESCRIPTIONS_BATCH_SIZE):
        scanned += len(batch)
        # All languages or none: the English fallback is spotted by comparing
        # a game's languages, which must come from the same fetch.
        try:
            rows = [
                row
                for language in languages
                for row in description_rows(
                    list(batch),
                    language,
                    steam.get_store_items(
                        list(batch),
                        {"include_full_description": True},
                        language=language,
                    ),
                )
            ]
        except Exception:
            context.log.exception(f"Batch starting at app_id={batch[0]} failed")
            batches_failed += 1
            continue

        clickhouse.insert(
            "steam_game_descriptions",
            rows,
            ["app_id", "language", "description_bbcode"],
        )
        missing += sum(1 for *_, description in rows if description is None)

        elapsed = time.monotonic() - start
        context.log.info(
            f"Scanned {scanned}/{total} ({scanned / total:.0%}) "
            f"— {scanned / elapsed:.0f} games/s"
        )

    if batches_failed:
        context.log.warning(
            f"{batches_failed} batches failed, picked up on the next run "
            f"(the next day for an already fetched game)"
        )

    return MaterializeResult(
        metadata={
            "games_scanned": MetadataValue.int(scanned),
            "descriptions_missing": MetadataValue.int(missing),
            "batches_failed": MetadataValue.int(batches_failed),
        }
    )
