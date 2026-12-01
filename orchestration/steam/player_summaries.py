import itertools
import json
import time
from typing import Any

from dagster import (
    AssetExecutionContext,
    Config,
    MaterializeResult,
    MetadataValue,
    asset,
)

from orchestration.clickhouse import ClickHouseResource
from orchestration.steam.resources import PLAYER_SUMMARIES_BATCH_SIZE, SteamResource

# One insert every 5,000 players rather than one per request.
INSERT_EVERY_BATCHES = 50

# Authors never fetched first, then the night's slice of the cycle:
# steamid % cycle_days = day number % cycle_days, so each author comes back
# every cycle_days nights and every night carries the same load. A profile
# older than a cycle (failed batch, run over its cap) is taken back on the
# next run.
# review_window_highlight is read from its previous build: it is built after
# this asset, its new winners get their profile the next night.
SELECT_AUTHORS_SQL = """
WITH
fetched_players AS (
    SELECT steamid
    FROM steam_player_summaries
),

overdue_players AS (
    SELECT steamid
    FROM steam_player_summaries
    WHERE loaded_at < now() - INTERVAL {cycle_days:UInt32} + 1 DAY
),

displayed_authors AS (
    -- Same type on both sides: otherwise UNION ALL yields a Variant that min() rejects.
    SELECT author_steamid AS steamid, toInt32(rank_in_game) AS rank
    FROM prep.review_highlight_pick
    UNION ALL
    SELECT author_steamid AS steamid, rank
    FROM report.review_window_highlight
)

SELECT steamid
FROM displayed_authors
WHERE
    steamid IS NOT NULL
    AND (
        steamid NOT IN fetched_players
        OR steamid % {cycle_days:UInt32} = toRelativeDayNum(today()) % {cycle_days:UInt32}
        OR steamid IN overdue_players
    )
GROUP BY steamid
ORDER BY steamid IN fetched_players, min(rank), steamid
LIMIT {max_players:UInt32}
"""


class SteamPlayerSummariesConfig(Config):
    max_players: int = 200_000
    cycle_days: int = 90


def player_summary_rows(
    steamids: list[int], players: list[dict[str, Any]]
) -> list[tuple[int, str | None]]:
    """A NULL payload marks a deleted account, so it waits for the next refresh."""
    payloads = {int(player["steamid"]): json.dumps(player) for player in players}
    return [(steamid, payloads.get(steamid)) for steamid in steamids]


@asset(
    group_name="ingest",
    deps=["review_highlight_pick"],
    description=(
        "Steam profiles (display name, avatar, profile URL) of the authors of "
        "the reviews shown on the website -> raw.steam_player_summaries. "
        "Missing profiles first, then one slice of steamids per night, "
        "each author coming back every cycle_days nights."
    ),
)
def steam_player_summaries(
    context: AssetExecutionContext,
    config: SteamPlayerSummariesConfig,
    steam: SteamResource,
    clickhouse: ClickHouseResource,
) -> MaterializeResult:
    steamids = [
        row["steamid"]
        for row in clickhouse.query(
            SELECT_AUTHORS_SQL,
            {"cycle_days": config.cycle_days, "max_players": config.max_players},
        )
    ]
    total = len(steamids)
    context.log.info(
        f"Profiles of {total} authors (batches of {PLAYER_SUMMARIES_BATCH_SIZE})"
    )

    scanned = 0
    upserted = 0
    missing = 0
    batches_failed = 0
    pending: list[tuple[int, str | None]] = []
    start = time.monotonic()

    def flush() -> None:
        clickhouse.insert("steam_player_summaries", pending, ["steamid", "payload"])
        pending.clear()

    for index, batch in enumerate(
        itertools.batched(steamids, PLAYER_SUMMARIES_BATCH_SIZE), start=1
    ):
        scanned += len(batch)
        try:
            players = steam.get_player_summaries(list(batch))
        except Exception:
            context.log.exception(f"Batch starting at steamid={batch[0]} failed")
            batches_failed += 1
            continue

        rows = player_summary_rows(list(batch), players)
        pending.extend(rows)
        upserted += len(rows)
        missing += sum(1 for _, payload in rows if payload is None)

        if index % INSERT_EVERY_BATCHES == 0:
            flush()
            elapsed = time.monotonic() - start
            context.log.info(
                f"Scanned {scanned}/{total} ({scanned / total:.0%}) "
                f"— {scanned / elapsed:.0f} players/s — {missing} missing"
            )

    flush()

    if batches_failed and not upserted:
        # A revoked or missing key fails every batch.
        raise RuntimeError(f"All {batches_failed} batches failed")
    if batches_failed:
        context.log.warning(
            f"{batches_failed} batches failed, picked up on the next run "
            f"(after {config.cycle_days + 1} days for an already fetched profile)"
        )

    return MaterializeResult(
        metadata={
            "players_scanned": MetadataValue.int(scanned),
            "rows_upserted": MetadataValue.int(upserted),
            "players_missing": MetadataValue.int(missing),
            "batches_failed": MetadataValue.int(batches_failed),
        }
    )
