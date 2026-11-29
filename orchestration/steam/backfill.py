import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import httpx
from clickhouse_connect.driver.exceptions import ClickHouseError
from dagster import (
    AssetExecutionContext,
    MaterializeResult,
    MetadataValue,
    asset,
    get_dagster_logger,
)

from orchestration.clickhouse import ClickHouseResource
from orchestration.steam.resources import SteamApiError, SteamResource

HEAVY_REVIEW_THRESHOLD = 10000
HEAVY_PAGE_FLUSH_INTERVAL = 1000


# The census total includes reviews the listing never serves (~11% on Chinese games).
STOP_TOLERANCE_RATIO = 0.15
STOP_TOLERANCE_MIN = 50
STOP_MAX_RETRIES = 6
STOP_BACKOFF_BASE_SECONDS = 5.0
# Retries of page 1 when Steam omits its query_summary.
SUMMARY_RETRIES = 2


def stop_tolerance(total_reviews: int | None) -> int:
    return max(STOP_TOLERANCE_MIN, int((total_reviews or 0) * STOP_TOLERANCE_RATIO))


ABSENT_STEAM_IDS = """
SELECT app_id, total_reviews FROM steam_review_counts
WHERE last_backfill_at IS NULL AND NOT is_delisted
ORDER BY total_reviews ASC NULLS FIRST
"""

REVIEW_COLUMNS = [
    "recommendation_id",
    "app_id",
    "payload",
    "timestamp_created",
    "timestamp_updated",
]

# The SETs all read the values from before the UPDATE.
MARK_BACKFILLED_SQL = """
UPDATE steam_review_counts
SET last_backfill_at = now64(6),
    total_reviews_backfilled = transform(
        app_id, {ids:Array(UInt32)}, {fetched:Array(Int64)}, toInt64(0)
    ),
    last_seen_timestamp_updated = greatest(
        coalesce(last_seen_timestamp_updated, 0),
        transform(app_id, {ids:Array(UInt32)}, {max_ts:Array(Int64)}, toInt64(0))
    )
WHERE app_id IN {ids:Array(UInt32)}
"""


def mark_backfilled(
    clickhouse: ClickHouseResource, marks: list[tuple[int, int, int]]
) -> None:
    """Marks games as backfilled: (app_id, reviews loaded, max timestamp_updated)."""
    if not marks:
        return
    ids, fetched, max_ts = zip(*marks)
    clickhouse.command(
        MARK_BACKFILLED_SQL,
        {"ids": list(ids), "fetched": list(fetched), "max_ts": list(max_ts)},
    )


def insert_reviews(clickhouse: ClickHouseResource, rows: list[tuple]) -> None:
    clickhouse.insert("steam_reviews", rows, REVIEW_COLUMNS)


def fetch_first_page(
    steam: SteamResource, app_id: int
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Replays page 1 when Steam omits the query_summary, otherwise there is no stop safeguard."""
    for _ in range(SUMMARY_RETRIES + 1):
        review_page = steam.get_all_reviews(app_id, cursor="*", language="all")
        summary = review_page.get("query_summary") or {}
        if summary.get("total_reviews") is not None:
            return review_page, summary
    get_dagster_logger().warning(
        f"app_id={app_id}: page 1 without query_summary after {SUMMARY_RETRIES} retries"
    )
    return review_page, None


CENSUS_WORKERS = 5
CENSUS_BATCH_SIZE = 100


class ReviewPages:
    """Replays the same cursor as long as an end signal leaves a gap to the total > `stop_tolerance`."""

    def __init__(
        self, steam: SteamResource, app_id: int, total_reviews: int | None
    ) -> None:
        self.steam = steam
        self.app_id = app_id
        self.total_reviews = total_reviews
        self.summary: dict[str, Any] | None = None
        self.complete = False

    def __iter__(self) -> Iterator[list[dict[str, Any]]]:
        logger = get_dagster_logger()
        app_id = self.app_id
        cursor = "*"
        fetched = 0
        stop_retries = 0
        while True:
            if cursor == "*" and self.summary is None and stop_retries == 0:
                review_page, self.summary = fetch_first_page(self.steam, app_id)
                if self.summary is not None:
                    self.total_reviews = self.summary["total_reviews"]
            else:
                review_page = self.steam.get_all_reviews(
                    app_id, cursor=cursor, language="all"
                )
            total_reviews = self.total_reviews
            reviews = review_page.get("reviews") or []
            next_cursor = review_page.get("cursor")

            if not reviews or not next_cursor or next_cursor == cursor:
                missing = (total_reviews or 0) - fetched
                if total_reviews is None:
                    return
                if missing <= stop_tolerance(total_reviews):
                    self.complete = True
                    return
                if stop_retries >= STOP_MAX_RETRIES:
                    logger.warning(
                        f"app_id={app_id}: pagination abandoned at {fetched}/{total_reviews} "
                        f"reviews ({missing} missing) after {STOP_MAX_RETRIES} retries"
                    )
                    return
                stop_retries += 1
                delay = STOP_BACKOFF_BASE_SECONDS * 2 ** (stop_retries - 1)
                logger.warning(
                    f"app_id={app_id}: premature end at {fetched}/{total_reviews} reviews "
                    f"({missing} missing); retrying the same cursor "
                    f"{stop_retries}/{STOP_MAX_RETRIES} in {delay:.0f}s"
                )
                time.sleep(delay)
                continue

            stop_retries = 0
            fetched += len(reviews)
            cursor = next_cursor
            yield reviews


def fetch_steam_reviews(
    steam: SteamResource, app_id: int, total_reviews: int | None
) -> tuple[list[dict[str, Any]], ReviewPages]:
    pages = ReviewPages(steam, app_id, total_reviews)
    return [review for page in pages for review in page], pages


def reviews_to_rows(app_id: int, reviews: list["dict"]) -> list[tuple]:
    return [
        (
            int(review["recommendationid"]),
            app_id,
            json.dumps(review),
            review["timestamp_created"],
            review["timestamp_updated"],
        )
        for review in reviews
    ]


def backfill_heavy_app_id(
    steam: SteamResource,
    clickhouse: ClickHouseResource,
    context: AssetExecutionContext,
    app_id: int,
    total_reviews: int | None,
) -> tuple[int, bool]:
    """Returns (reviews loaded, backfill complete)."""
    fetched = 0
    max_ts = 0
    pending_rows: list[tuple] = []
    pages_since_flush = 0
    pages = ReviewPages(steam, app_id, total_reviews)
    for reviews in pages:
        for review in reviews:
            max_ts = max(max_ts, review["timestamp_updated"])
        pending_rows.extend(reviews_to_rows(app_id, reviews))
        fetched += len(reviews)
        pages_since_flush += 1
        if pages_since_flush >= HEAVY_PAGE_FLUSH_INTERVAL:
            insert_reviews(clickhouse, pending_rows)
            pending_rows = []
            pages_since_flush = 0
    insert_reviews(clickhouse, pending_rows)

    total_reviews = pages.total_reviews
    if not pages.complete:
        context.log.warning(
            f"[heavy] app_id={app_id}: only {fetched}/{total_reviews} reviews, "
            "last_backfill_at left NULL (will be retried on the next run)"
        )
        return fetched, False

    # Last: a stop before this makes the game replay, and raw deduplicates.
    mark_backfilled(clickhouse, [(app_id, fetched, max_ts)])
    context.log.info(f"[heavy] app_id={app_id}: {fetched} reviews loaded")
    return fetched, True


@asset(
    group_name="load",
    deps=["steam_review_counts"],
    description="Backfill of Steam reviews (full payload) -> raw.steam_reviews.",
)
def steam_reviews_backfill(
    context: AssetExecutionContext,
    steam: SteamResource,
    clickhouse: ClickHouseResource,
) -> MaterializeResult:
    rows = clickhouse.query(ABSENT_STEAM_IDS)
    zero_ids: list[int] = []
    light_apps: list[tuple[int, int | None]] = []
    heavy_apps: list[tuple[int, int | None]] = []
    for row in rows:
        total_reviews = row["total_reviews"]
        if total_reviews == 0:
            zero_ids.append(row["app_id"])
        elif (total_reviews or 0) > HEAVY_REVIEW_THRESHOLD:
            heavy_apps.append((row["app_id"], total_reviews))
        else:
            light_apps.append((row["app_id"], total_reviews))

    total = len(zero_ids) + len(light_apps) + len(heavy_apps)
    context.log.info(
        f"Backfill of {total} Steam games: {len(zero_ids)} without reviews "
        f"(total_reviews=0, marked without an API call), {len(light_apps)} light "
        f"(batches of {CENSUS_BATCH_SIZE}, {CENSUS_WORKERS} workers) and "
        f"{len(heavy_apps)} heavy (> {HEAVY_REVIEW_THRESHOLD} reviews, "
        f"processed one by one with streamed pagination)"
    )

    loaded = 0
    backfilled = 0
    incomplete = 0
    start = time.monotonic()

    if zero_ids:
        mark_backfilled(clickhouse, [(app_id, 0, 0) for app_id in zero_ids])
        backfilled += len(zero_ids)
        context.log.info(
            f"[no reviews] {len(zero_ids)} games marked backfilled directly, "
            "0 API calls."
        )

    with ThreadPoolExecutor(max_workers=CENSUS_WORKERS) as pool:
        for batch_num, batch_start in enumerate(
            range(0, len(light_apps), CENSUS_BATCH_SIZE), start=1
        ):
            batch = light_apps[batch_start : batch_start + CENSUS_BATCH_SIZE]
            reviews_by_app = pool.map(
                lambda app: fetch_steam_reviews(steam, app[0], app[1]),
                batch,
            )
            batch_rows = []
            marks = []
            for (app_id, _), (app_reviews, pages) in zip(batch, reviews_by_app):
                app_total = pages.total_reviews
                if not pages.complete:
                    incomplete += 1
                    context.log.warning(
                        f"[light] app_id={app_id}: only {len(app_reviews)}/{app_total} "
                        "reviews, skipped and last_backfill_at left NULL "
                        "(will be retried on the next run)"
                    )
                    continue
                batch_rows.extend(reviews_to_rows(app_id, app_reviews))
                app_max_ts = max(
                    (r["timestamp_updated"] for r in app_reviews), default=0
                )
                marks.append((app_id, len(app_reviews), app_max_ts))
            # Marking last: a stop makes the batch replay.
            insert_reviews(clickhouse, batch_rows)
            mark_backfilled(clickhouse, marks)
            loaded += len(batch_rows)
            backfilled += len(marks)
            elapsed = time.monotonic() - start
            rate = backfilled / elapsed if elapsed > 0 else 0
            eta_min = (total - backfilled) / rate / 60 if rate > 0 else float("inf")
            context.log.info(
                f"[light] Backfilled {backfilled}/{total} ({backfilled / total:.0%}) "
                f"— {rate:.2f} games/s — {loaded} reviews loaded — ETA {eta_min:.0f} min"
            )
            if batch_num % 10 == 0:
                PAUSE_SECONDS = 120
                context.log.info(
                    f"Pausing {PAUSE_SECONDS}s after {batch_num} batches "
                    f"({backfilled} games processed)."
                )
                time.sleep(PAUSE_SECONDS)

    with ThreadPoolExecutor(max_workers=CENSUS_WORKERS) as pool:
        futures = {
            pool.submit(
                backfill_heavy_app_id, steam, clickhouse, context, app_id, total_reviews
            ): app_id
            for app_id, total_reviews in heavy_apps
        }
        for future in as_completed(futures):
            app_id = futures[future]
            try:
                app_loaded, complete = future.result()
            except (httpx.HTTPError, SteamApiError, ValueError, ClickHouseError):
                context.log.error(
                    f"[heavy] app_id={app_id}: failed, will be retried on the "
                    "next run (last_backfill_at not updated)"
                )
                continue
            loaded += app_loaded
            if not complete:
                incomplete += 1
                continue
            backfilled += 1
            elapsed = time.monotonic() - start
            rate = backfilled / elapsed if elapsed > 0 else 0
            eta_min = (total - backfilled) / rate / 60 if rate > 0 else float("inf")
            context.log.info(
                f"[heavy] Backfilled {backfilled}/{total} ({backfilled / total:.0%}) "
                f"— {loaded} reviews loaded — ETA {eta_min:.0f} min"
            )

    if incomplete:
        context.log.warning(
            f"{incomplete} games left incomplete (Steam pagination stopped too "
            "early despite retries): not marked, they will be picked up on the "
            "next run."
        )

    return MaterializeResult(
        metadata={
            "reviews_loaded": MetadataValue.int(loaded),
            "apps_backfilled": MetadataValue.int(backfilled),
            "apps_incomplete": MetadataValue.int(incomplete),
        }
    )
