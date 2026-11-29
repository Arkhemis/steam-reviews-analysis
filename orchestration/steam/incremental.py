import itertools
import json
import time
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, NamedTuple

from dagster import (
    AssetExecutionContext,
    MaterializeResult,
    MetadataValue,
    asset,
    get_dagster_logger,
)

from orchestration.clickhouse import PARAM_BATCH_SIZE, ClickHouseResource
from orchestration.steam.backfill import (
    REVIEW_COLUMNS,
    STOP_BACKOFF_BASE_SECONDS,
    STOP_MAX_RETRIES,
    fetch_first_page,
    stop_tolerance,
)
from orchestration.steam.resources import SteamResource

INCREMENTAL_WORKERS = 3

# Reviews kept in memory per game before insertion.
FLUSH_REVIEWS = 5000
PROGRESS_EVERY = 500

# Missing checkpoint (game backfilled without reviews): 0 = full pagination.
RELEVANT_APP_IDS = """
SELECT app_id,
       total_reviews,
       coalesce(last_seen_timestamp_updated, 0) AS last_seen_timestamp_updated
FROM steam_review_counts
WHERE last_backfill_at IS NOT NULL
  AND latest_timestamp_updated > coalesce(last_seen_timestamp_updated, 0)
"""

UPDATE_CHECKPOINT_SQL = """
UPDATE steam_review_counts
SET last_seen_timestamp_updated = greatest(
        coalesce(last_seen_timestamp_updated, 0),
        {max_timestamp_updated:Int64}
    )
WHERE app_id = {app_id:UInt32}
"""

# No FINAL: duplicates awaiting merge don't change a uniqExact.
STORED_COUNTS_SQL = """
WITH stored AS (
    SELECT app_id, uniqExact(recommendation_id) AS reviews_stored
    FROM steam_reviews
    GROUP BY app_id
)
SELECT c.app_id AS app_id,
       c.total_reviews_backfilled AS total_reviews_backfilled,
       ifNull(stored.reviews_stored, 0) AS reviews_stored
FROM steam_review_counts AS c
LEFT JOIN stored ON stored.app_id = c.app_id
WHERE c.last_backfill_at IS NOT NULL
SETTINGS final = 0, optimize_aggregation_in_order = 1, join_use_nulls = 1
"""

UPDATE_BACKFILLED_SQL = """
UPDATE steam_review_counts
SET total_reviews_backfilled = transform(
        app_id, {ids:Array(UInt32)}, {counts:Array(Int64)}, toInt64(0)
    )
WHERE app_id IN {ids:Array(UInt32)}
"""


class AppSync(NamedTuple):
    """Sync summary for one game."""

    reviews_fetched: int
    versions_inserted: int
    reached_checkpoint: bool


@asset(
    group_name="load",
    # Otherwise backfill and incremental paginate the same game in parallel.
    deps=["steam_review_counts", "steam_reviews_backfill"],
    description="Incremental backfill of Steam reviews (full payload) -> raw.steam_reviews.",
)
def steam_reviews_incremental(
    context: AssetExecutionContext,
    steam: SteamResource,
    clickhouse: ClickHouseResource,
) -> MaterializeResult:
    relevant_apps = clickhouse.query(RELEVANT_APP_IDS)
    total = len(relevant_apps)
    context.log.info(
        f"Incremental sync of {total} Steam games "
        f"({INCREMENTAL_WORKERS} workers, sent to the server every "
        f"{FLUSH_REVIEWS} reviews)"
    )

    reviews_fetched = 0
    review_versions_inserted = 0
    apps_updated = 0
    apps_incomplete = 0
    apps_failed = 0
    processed = 0

    with ThreadPoolExecutor(max_workers=INCREMENTAL_WORKERS) as pool:
        futures = {
            pool.submit(
                sync_app_reviews,
                steam,
                clickhouse,
                row["app_id"],
                row["last_seen_timestamp_updated"],
                row["total_reviews"],
            ): row["app_id"]
            for row in relevant_apps
        }
        for future in as_completed(futures):
            app_id = futures[future]
            processed += 1
            try:
                result = future.result()
            except Exception:
                apps_failed += 1
                context.log.exception(
                    f"app_id={app_id}: sync failed, "
                    "checkpoint unchanged (picked up on the next run)"
                )
                continue

            reviews_fetched += result.reviews_fetched
            if not result.reached_checkpoint:
                apps_incomplete += 1
                continue

            review_versions_inserted += result.versions_inserted
            apps_updated += 1
            if result.versions_inserted:
                context.log.info(
                    f"app_id={app_id}: {result.versions_inserted} versions inserted"
                )
            if processed % PROGRESS_EVERY == 0:
                context.log.info(
                    f"Synced {processed}/{total} games "
                    f"— {review_versions_inserted} versions inserted"
                )

    apps_recounted = recount_backfilled(clickhouse)
    context.log.info(
        f"total_reviews_backfilled recomputed from raw.steam_reviews "
        f"({apps_recounted} games corrected)"
    )

    if apps_incomplete:
        context.log.warning(
            f"{apps_incomplete} games left incomplete (checkpoint not reached): "
            "checkpoint unchanged, they will be picked up on the next run."
        )

    return MaterializeResult(
        metadata={
            "reviews_fetched": MetadataValue.int(reviews_fetched),
            "review_versions_inserted": MetadataValue.int(review_versions_inserted),
            "apps_updated": MetadataValue.int(apps_updated),
            "apps_incomplete": MetadataValue.int(apps_incomplete),
            "apps_failed": MetadataValue.int(apps_failed),
            "apps_recounted": MetadataValue.int(apps_recounted),
        }
    )


class NewReviewPages:
    """Pages after the checkpoint, served one by one (`filter=updated`: descending order)."""

    def __init__(
        self,
        steam: SteamResource,
        app_id: int,
        last_seen_timestamp_updated: int,
        total_reviews: int | None = None,
    ) -> None:
        self.steam = steam
        self.app_id = app_id
        self.last_seen_timestamp_updated = last_seen_timestamp_updated
        self.total_reviews = total_reviews
        self.has_checkpoint = last_seen_timestamp_updated > 0
        self.reached_checkpoint = False
        self.fetched = 0
        self.counted_cursor: str | None = None
        self.summary: dict[str, Any] | None = None

    def census_total_reached(self) -> bool:
        if self.total_reviews is None:
            return False
        return self.total_reviews - self.fetched <= stop_tolerance(self.total_reviews)

    def __iter__(self) -> Iterator[list[dict[str, Any]]]:
        logger = get_dagster_logger()
        cursor = "*"
        stop_retries = 0

        while True:
            # Today's total, fresher than the one in the database, serves as stop proof.
            if cursor == "*" and self.summary is None and stop_retries == 0:
                review_page, self.summary = fetch_first_page(self.steam, self.app_id)
                if self.summary is not None:
                    self.total_reviews = self.summary["total_reviews"]
            else:
                review_page = self.steam.get_all_reviews(
                    self.app_id, cursor=cursor, language="all"
                )
            reviews = review_page.get("reviews") or []
            next_cursor = review_page.get("cursor")

            page: list[dict[str, Any]] = []
            passed_checkpoint = False
            for review in reviews:
                # Ties kept: same second as the checkpoint, deduplicated afterwards.
                if review["timestamp_updated"] < self.last_seen_timestamp_updated:
                    logger.info(
                        f"app_id={self.app_id}: pagination stopped at checkpoint "
                        f"timestamp_updated={self.last_seen_timestamp_updated}"
                    )
                    self.reached_checkpoint = True
                    passed_checkpoint = True
                    break
                if review["timestamp_updated"] == self.last_seen_timestamp_updated:
                    self.reached_checkpoint = True
                page.append(review)

            # A replayed page only counts once.
            if reviews and cursor != self.counted_cursor:
                self.fetched += len(reviews)
                self.counted_cursor = cursor

            stalled = not reviews or not next_cursor or next_cursor == cursor
            give_up = stalled and stop_retries >= STOP_MAX_RETRIES
            # Without a checkpoint, the census total serves as stop proof.
            if stalled and not self.has_checkpoint and self.census_total_reached():
                self.reached_checkpoint = True
            # With a checkpoint, only the full total proves it: all reviews are more recent.
            if stalled and self.fetched >= (self.total_reviews or float("inf")):
                self.reached_checkpoint = True

            if page and (self.reached_checkpoint or not stalled or give_up):
                yield page
            if passed_checkpoint:
                return

            if stalled:
                if self.reached_checkpoint:
                    return
                # Steam often announces false ends: replay the same cursor.
                if give_up:
                    if not self.has_checkpoint:
                        self.reached_checkpoint = True
                        return
                    logger.warning(
                        f"app_id={self.app_id}: checkpoint not reached after "
                        f"{STOP_MAX_RETRIES} cursor retries"
                    )
                    return
                stop_retries += 1
                delay = STOP_BACKOFF_BASE_SECONDS * 2 ** (stop_retries - 1)
                logger.warning(
                    f"app_id={self.app_id}: premature end before the checkpoint; "
                    f"retrying the same cursor {stop_retries}/{STOP_MAX_RETRIES} "
                    f"in {delay:.0f}s"
                )
                time.sleep(delay)
                continue

            stop_retries = 0
            cursor = next_cursor


def iter_review_batches(
    pages: Iterable[list[dict[str, Any]]], size: int
) -> Iterator[list[dict[str, Any]]]:
    """Groups pages into batches of at least `size` reviews."""
    batch: list[dict[str, Any]] = []
    for page in pages:
        batch.extend(page)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def sync_app_reviews(
    steam: SteamResource,
    clickhouse: ClickHouseResource,
    app_id: int,
    last_seen_timestamp_updated: int,
    total_reviews: int | None = None,
) -> AppSync:
    """The checkpoint only advances after the inserts; raw deduplicates what a retry re-inserts."""
    logger = get_dagster_logger()
    pages = NewReviewPages(steam, app_id, last_seen_timestamp_updated, total_reviews)
    fetched = 0
    versions_inserted = 0
    max_timestamp_updated = last_seen_timestamp_updated

    for batch in iter_review_batches(pages, FLUSH_REVIEWS):
        fetched += len(batch)
        max_timestamp_updated = max(
            max_timestamp_updated,
            max(review["timestamp_updated"] for review in batch),
        )
        versions_inserted += insert_versions(clickhouse, app_id, batch)

    if not pages.reached_checkpoint:
        logger.warning(f"app_id={app_id}: checkpoint not reached")
        return AppSync(fetched, 0, False)

    clickhouse.command(
        UPDATE_CHECKPOINT_SQL,
        {"app_id": app_id, "max_timestamp_updated": max_timestamp_updated},
    )
    return AppSync(fetched, versions_inserted, True)


def insert_versions(
    clickhouse: ClickHouseResource, app_id: int, reviews: list[dict[str, Any]]
) -> int:
    """No prior read: only the checkpoint's second can produce duplicates, and raw deduplicates."""
    if not reviews:
        return 0

    # Steam sometimes re-serves a review from one page to the next.
    versions = {
        (int(review["recommendationid"]), review["timestamp_updated"]): review
        for review in reviews
    }
    rows = [review_to_row(app_id, review) for review in versions.values()]
    clickhouse.insert("steam_reviews", rows, REVIEW_COLUMNS)
    return len(rows)


def recount_backfilled(clickhouse: ClickHouseResource) -> int:
    """Realigns total_reviews_backfilled with raw.steam_reviews; returns the number of games fixed."""
    drifted = [
        (row["app_id"], row["reviews_stored"])
        for row in clickhouse.query(STORED_COUNTS_SQL)
        if row["total_reviews_backfilled"] != row["reviews_stored"]
    ]
    for batch in itertools.batched(drifted, PARAM_BATCH_SIZE):
        ids, counts = zip(*batch)
        clickhouse.command(
            UPDATE_BACKFILLED_SQL, {"ids": list(ids), "counts": list(counts)}
        )
    return len(drifted)


def review_to_row(app_id: int, review: dict[str, Any]) -> tuple:
    return (
        int(review["recommendationid"]),
        app_id,
        json.dumps(review),
        review["timestamp_created"],
        review["timestamp_updated"],
    )
