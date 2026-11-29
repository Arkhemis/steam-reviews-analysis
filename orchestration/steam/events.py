import hashlib
import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any, NamedTuple

from dagster import (
    AssetExecutionContext,
    Config,
    MaterializeResult,
    MetadataValue,
    asset,
    get_dagster_logger,
)

from orchestration.clickhouse import ClickHouseResource
from orchestration.steam.resources import SteamApiError, SteamResource

EVENTS_WORKERS = 8
EVENTS_BATCH_SIZE = 100
EVENTS_PAGE_SIZE = 100


MIN_TOTAL_REVIEWS = 100

NO_ANNOUNCEMENT_HUB = 42

SELECT_APPS_SQL = """
WITH apps_with_events AS (
    SELECT DISTINCT app_id FROM steam_events
)
SELECT
    app_id,
    app_id IN apps_with_events AS has_events
FROM steam_review_counts
WHERE total_reviews >= {min_total_reviews:Int64}
ORDER BY total_reviews DESC
"""


KNOWN_EVENT_SQL = """
SELECT 1
FROM steam_events
WHERE app_id = {app_id:UInt32} AND gid IN {gids:Array(String)}
LIMIT 1
"""

# Per game: a list of (app_id, gid) exceeds the 128 KiB of http_max_field_value_size.
KNOWN_HASHES_SQL = """
SELECT app_id, gid, payload_hash
FROM steam_events
WHERE app_id IN {app_ids:Array(UInt32)}
"""

EVENT_COLUMNS = ["gid", "app_id", "payload", "payload_hash", "rtime32_start_time"]


class SteamEventsConfig(Config):
    full_refresh: bool = False


class AppEvents(NamedTuple):
    app_id: int
    events: list[dict[str, Any]]
    missing_hub: bool = False
    failed: bool = False


@asset(
    group_name="ingest",
    deps=["steam_review_counts"],
    description=(
        "Steam announcements (patch notes, updates, news) of games above the threshold. "
        "Recent page only for already ingested games, unless full_refresh."
    ),
)
def steam_events(
    context: AssetExecutionContext,
    config: SteamEventsConfig,
    steam: SteamResource,
    clickhouse: ClickHouseResource,
) -> MaterializeResult:
    apps = [
        (row["app_id"], config.full_refresh or not row["has_events"])
        for row in clickhouse.query(
            SELECT_APPS_SQL, {"min_total_reviews": MIN_TOTAL_REVIEWS}
        )
    ]
    total = len(apps)
    full_history = sum(1 for _, whole in apps if whole)
    context.log.info(
        f"Announcements of {total} games (>= {MIN_TOTAL_REVIEWS} reviews, "
        f"{full_history} with full history, {EVENTS_WORKERS} workers, "
        f"batches of {EVENTS_BATCH_SIZE})"
    )

    scanned = 0
    events_fetched = 0
    events_written = 0
    apps_without_hub = 0
    apps_failed = 0
    start = time.monotonic()

    with ThreadPoolExecutor(max_workers=EVENTS_WORKERS) as pool:
        for batch_start in range(0, total, EVENTS_BATCH_SIZE):
            batch = apps[batch_start : batch_start + EVENTS_BATCH_SIZE]
            results = list(
                pool.map(lambda app: fetch_app_events(steam, clickhouse, *app), batch)
            )

            batch_rows = [
                event_to_row(result.app_id, event)
                for result in results
                for event in result.events
            ]
            events_written += write_events(clickhouse, batch_rows)

            scanned += len(batch)
            events_fetched += len(batch_rows)
            apps_without_hub += sum(1 for r in results if r.missing_hub)
            apps_failed += sum(1 for r in results if r.failed)

            elapsed = time.monotonic() - start
            rate = scanned / elapsed if elapsed > 0 else 0
            eta_min = (total - scanned) / rate / 60 if rate > 0 else float("inf")
            context.log.info(
                f"Scanned {scanned}/{total} ({scanned / total:.0%}) "
                f"— {rate:.2f} games/s — {events_fetched} announcements "
                f"({events_written} written) — ETA {eta_min:.0f} min"
            )

    if apps_without_hub:
        context.log.info(
            f"{apps_without_hub} games without an announcement hub (success={NO_ANNOUNCEMENT_HUB}): "
        )
    if apps_failed:
        context.log.warning(f"{apps_failed} games failed, picked up on the next run")

    return MaterializeResult(
        metadata={
            "apps_scanned": MetadataValue.int(scanned),
            "apps_full_history": MetadataValue.int(full_history),
            "events_fetched": MetadataValue.int(events_fetched),
            "events_written": MetadataValue.int(events_written),
            "apps_without_hub": MetadataValue.int(apps_without_hub),
            "apps_failed": MetadataValue.int(apps_failed),
            "full_refresh": MetadataValue.bool(config.full_refresh),
        }
    )


def write_events(clickhouse: ClickHouseResource, rows: list[tuple]) -> int:
    """Only inserts new or modified announcements, so that loaded_at stays meaningful."""
    latest = {(row[1], row[0]): row for row in rows}
    if not latest:
        return 0
    app_ids = sorted({app_id for app_id, _ in latest})
    known = {
        (row["app_id"], row["gid"]): row["payload_hash"]
        for row in clickhouse.query(KNOWN_HASHES_SQL, {"app_ids": app_ids})
    }
    changed = [row for key, row in latest.items() if known.get(key) != row[3]]
    clickhouse.insert("steam_events", changed, EVENT_COLUMNS)
    return len(changed)


def has_known_event(
    clickhouse: ClickHouseResource, app_id: int, events: list[dict[str, Any]]
) -> bool:
    gids = [event_gid(event) for event in events]
    return bool(clickhouse.query(KNOWN_EVENT_SQL, {"app_id": app_id, "gids": gids}))


def iter_app_events(
    steam: SteamResource,
    clickhouse: ClickHouseResource,
    app_id: int,
    whole_history: bool,
) -> Iterator[dict[str, Any]]:
    offset = 0
    while True:
        page = steam.get_events(app_id, count=EVENTS_PAGE_SIZE, offset=offset)
        events = page.get("events") or []
        if not events:
            return
        yield from events
        # Descending sort: a known gid means the backlog has been caught up.
        if not whole_history and has_known_event(clickhouse, app_id, events):
            return
        offset += len(events)


def fetch_app_events(
    steam: SteamResource,
    clickhouse: ClickHouseResource,
    app_id: int,
    whole_history: bool,
) -> AppEvents:
    logger = get_dagster_logger()
    try:
        return AppEvents(
            app_id, list(iter_app_events(steam, clickhouse, app_id, whole_history))
        )
    except SteamApiError as exc:
        if exc.success == NO_ANNOUNCEMENT_HUB:
            return AppEvents(app_id, [], missing_hub=True)
        logger.warning(f"app_id={app_id}: announcements refused by Steam ({exc})")
        return AppEvents(app_id, [], failed=True)
    except Exception:
        logger.exception(f"app_id={app_id}: failed to fetch announcements")
        return AppEvents(app_id, [], failed=True)


def event_gid(event: dict[str, Any]) -> str:
    # Steam sometimes leaves gid at 0: without a fallback, announcements overwrite each other on (app_id, gid).
    gid = str(event["gid"])
    if gid == "0":
        return str(event.get("announcement_body", {}).get("gid") or gid)
    return gid


def event_to_row(app_id: int, event: dict[str, Any]) -> tuple:
    payload = json.dumps(event)
    return (
        event_gid(event),
        app_id,
        payload,
        payload_hash(payload),
        event.get("rtime32_start_time"),
    )


def payload_hash(payload: str) -> int:
    # Python's hash() changes with every process.
    digest = hashlib.blake2b(payload.encode(), digest_size=8).digest()
    return int.from_bytes(digest, "little")
