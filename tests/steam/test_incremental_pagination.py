"""Stop of a game's incremental pagination without a checkpoint."""

from typing import Any

import pytest

from orchestration.steam import incremental
from orchestration.steam.backfill import SUMMARY_RETRIES
from orchestration.steam.incremental import NewReviewPages, sync_app_reviews

PAGE_CURSOR = "page2"


def summary(total_reviews: int | None) -> dict[str, Any]:
    """query_summary of page 1, absent when `total_reviews` is None."""
    if total_reviews is None:
        return {}
    return {"query_summary": {"total_reviews": total_reviews, "review_score": 6}}


class FakeSteam:
    """Serves a page of reviews, then the end of pagination announced by Steam."""

    def __init__(
        self, reviews: list[dict[str, Any]], total_reviews: int | None = None
    ) -> None:
        self.reviews = reviews
        self.total_reviews = total_reviews
        self.calls: list[str] = []

    def get_all_reviews(self, app_id: int, *, cursor: str, language: str) -> dict:
        self.calls.append(cursor)
        if cursor == "*":
            return {
                "reviews": self.reviews,
                "cursor": PAGE_CURSOR,
                **summary(self.total_reviews),
            }
        return {"reviews": [], "cursor": None}


@pytest.fixture
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    delays: list[float] = []
    monkeypatch.setattr(incremental.time, "sleep", delays.append)
    return delays


def reviews(count: int) -> list[dict[str, Any]]:
    return [
        {
            "recommendationid": str(1000 + i),
            "timestamp_created": 1_700_000_000 + i,
            "timestamp_updated": 1_700_000_000 + i,
        }
        for i in range(count)
    ]


def test_stops_at_once_when_census_total_is_reached(slept: list[float]) -> None:
    """86 reviews served for 86 censused: the announced end is real."""
    steam = FakeSteam(reviews(86), total_reviews=86)
    pages = NewReviewPages(
        steam, app_id=3544130, last_seen_timestamp_updated=0, total_reviews=86
    )

    served = [review for page in pages for review in page]

    assert len(served) == 86
    assert pages.reached_checkpoint
    assert slept == []
    assert steam.calls == ["*", PAGE_CURSOR]


def test_retries_when_census_total_is_far_from_reached(slept: list[float]) -> None:
    """86 reviews served for 1000 censused: the announced end is suspect."""
    steam = FakeSteam(reviews(86), total_reviews=1000)
    pages = NewReviewPages(
        steam, app_id=3544130, last_seen_timestamp_updated=0, total_reviews=1000
    )

    list(pages)

    assert slept == [5.0, 10.0, 20.0, 40.0, 80.0, 160.0]


def test_page_one_total_replaces_the_stale_one(slept: list[float]) -> None:
    """The database believes in 1000 reviews, Steam announces 86: trust Steam."""
    steam = FakeSteam(reviews(86), total_reviews=86)
    pages = NewReviewPages(
        steam, app_id=3544130, last_seen_timestamp_updated=0, total_reviews=1000
    )

    list(pages)

    assert pages.total_reviews == 86
    assert pages.summary["review_score"] == 6
    assert slept == []


def test_replays_page_one_when_the_summary_is_missing(slept: list[float]) -> None:
    """Without a summary, keep the known total after a few retries of page 1."""
    steam = FakeSteam(reviews(86), total_reviews=None)
    pages = NewReviewPages(
        steam, app_id=3544130, last_seen_timestamp_updated=0, total_reviews=86
    )

    list(pages)

    assert pages.summary is None
    assert steam.calls == ["*"] * (SUMMARY_RETRIES + 1) + [PAGE_CURSOR]
    assert pages.reached_checkpoint


class FakeClickHouse:
    def __init__(self) -> None:
        self.inserted: list[tuple] = []
        self.checkpoints: list[dict] = []

    def insert(self, table: str, rows: list[tuple], column_names: list[str]) -> None:
        self.inserted.extend(rows)

    def command(self, sql: str, parameters: dict) -> None:
        self.checkpoints.append(parameters)


def test_sync_hands_the_census_total_to_the_paginator(slept: list[float]) -> None:
    """The census total must reach the paginator, otherwise nothing changes."""
    steam = FakeSteam(reviews(86), total_reviews=None)
    clickhouse = FakeClickHouse()

    result = sync_app_reviews(
        steam,
        clickhouse,
        app_id=3544130,
        last_seen_timestamp_updated=0,
        total_reviews=86,
    )

    assert result.reached_checkpoint
    assert len(clickhouse.inserted) == 86
    assert slept == []


def test_sync_keeps_the_checkpoint_when_it_is_missed(
    slept: list[float],
) -> None:
    """Failed pagination: the checkpoint doesn't move."""
    steam = FakeSteam(reviews(86), total_reviews=1000)
    clickhouse = FakeClickHouse()

    # Checkpoint older than all served reviews: never reached.
    result = sync_app_reviews(
        steam,
        clickhouse,
        app_id=3544130,
        last_seen_timestamp_updated=1_600_000_000,
    )

    assert not result.reached_checkpoint
    assert result.versions_inserted == 0
    # Without a transaction, the versions remain: the retry restarts from the same checkpoint.
    assert len(clickhouse.inserted) == 86
    assert clickhouse.checkpoints == []


def test_all_reviews_newer_than_the_checkpoint_close_it(slept: list[float]) -> None:
    """The game's only review edited: the checkpoint is never reached, the total suffices."""
    steam = FakeSteam(reviews(1), total_reviews=1)
    clickhouse = FakeClickHouse()

    result = sync_app_reviews(
        steam,
        clickhouse,
        app_id=3544130,
        last_seen_timestamp_updated=1_600_000_000,
    )

    assert result.reached_checkpoint
    assert slept == []
    assert clickhouse.checkpoints


class FakeSteamTerminalPage:
    """Serves the same non-empty page without a cursor: the response is final right away."""

    def __init__(self, reviews: list[dict[str, Any]], total_reviews: int) -> None:
        self.reviews = reviews
        self.total_reviews = total_reviews
        self.calls: list[str] = []

    def get_all_reviews(self, app_id: int, *, cursor: str, language: str) -> dict:
        self.calls.append(cursor)
        return {
            "reviews": self.reviews,
            "cursor": None,
            **summary(self.total_reviews),
        }


def test_stops_on_a_terminal_page_that_still_carries_reviews(
    slept: list[float],
) -> None:
    """A last page without a cursor must count, and serve its reviews."""
    steam = FakeSteamTerminalPage(reviews(86), total_reviews=86)
    pages = NewReviewPages(
        steam, app_id=3544130, last_seen_timestamp_updated=0, total_reviews=86
    )

    served = [review for page in pages for review in page]

    assert len(served) == 86
    assert pages.reached_checkpoint
    assert slept == []
    assert steam.calls == ["*"]


def test_does_not_accumulate_the_same_page_across_retries(slept: list[float]) -> None:
    """Replaying a cursor doesn't get closer to the census total: 100 reviews out of 700."""
    steam = FakeSteamTerminalPage(reviews(100), total_reviews=700)
    pages = NewReviewPages(
        steam, app_id=3544130, last_seen_timestamp_updated=0, total_reviews=700
    )

    list(pages)

    assert slept == [5.0, 10.0, 20.0, 40.0, 80.0, 160.0]
