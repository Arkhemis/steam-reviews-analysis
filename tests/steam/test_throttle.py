"""SteamResource per-endpoint throttle, with a fake clock and no network."""

import httpx
import pytest

from orchestration.steam import resources
from orchestration.steam.resources import SteamApiError, SteamResource


def steam_with_transport(handler) -> SteamResource:
    steam = SteamResource(min_interval_seconds=0.1, api_key="key")
    steam.setup_for_execution(None)
    steam._client = httpx.Client(transport=httpx.MockTransport(handler))
    return steam


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"success": 1, "response": {"query_summary": {}}})


def test_reviews_have_no_quota(clock):
    steam = steam_with_transport(ok)
    start = clock.now
    for _ in range(200):
        steam.get_all_reviews(730)
    assert clock.now - start == pytest.approx(19.9)


def test_other_endpoints_keep_the_fast_interval(clock):
    steam = steam_with_transport(ok)
    start = clock.now
    for _ in range(3):
        steam.get_events(730)
    assert clock.now - start == pytest.approx(0.2)


def test_429_pauses_reviews(clock):
    responses = iter([429, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(responses), json={"response": {}})

    steam = steam_with_transport(handler)
    start = clock.now
    steam.get_all_reviews(730)

    assert clock.now - start == pytest.approx(300)


def test_429s_in_flight_during_a_pause_do_not_extend_it(clock):
    steam = steam_with_transport(ok)
    steam._on_rate_limited("reviews", 730)
    clock.sleep(100)
    steam._on_rate_limited("reviews", 570)
    assert steam._lanes["reviews"].paused_until == pytest.approx(1300)


def test_429_on_reviews_leaves_other_endpoints_running(clock):
    steam = steam_with_transport(ok)
    steam._on_rate_limited("reviews", 730)
    start = clock.now
    steam.get_events(730)
    assert clock.now - start < 1


def test_store_items_have_their_own_interval(clock):
    steam = steam_with_transport(
        lambda request: httpx.Response(200, json={"response": {"store_items": []}})
    )
    start = clock.now
    for _ in range(3):
        steam.get_store_items([730], {})
    assert clock.now - start == pytest.approx(2.6)


def test_429_on_store_items_pauses_seconds_not_minutes(clock):
    responses = iter([429, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(responses), json={"response": {"store_items": []}})

    steam = steam_with_transport(handler)
    start = clock.now
    steam.get_store_items([730], {})

    assert clock.now - start == pytest.approx(5)
    assert steam._lanes["reviews"].paused_until == 0.0


def test_429_on_store_items_leaves_reviews_running(clock):
    steam = steam_with_transport(ok)
    steam._on_rate_limited("items", 730)
    start = clock.now
    steam.get_all_reviews(730)
    assert clock.now - start < 1


def test_429_on_players_pauses_an_hour(clock):
    responses = iter([429, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(next(responses), json={"response": {"players": []}})

    steam = steam_with_transport(handler)
    start = clock.now
    steam.get_player_summaries([76561198000000001])

    assert clock.now - start == pytest.approx(3600)


def test_giving_up_on_a_429_still_pauses_the_lane(clock):
    steam = steam_with_transport(
        lambda request: httpx.Response(429, json={"response": {}})
    )
    with pytest.raises(SteamApiError):
        steam.get_player_summaries([76561198000000001])

    assert steam._lanes["players"].paused_until == pytest.approx(clock.now + 3600)


def test_a_slot_reserved_before_a_429_waits_for_the_pause(clock, monkeypatch):
    steam = steam_with_transport(ok)
    steam._throttle("reviews")
    start = clock.now

    # Another thread gets a 429 while this one waits for its slot.
    def sleep_then_429(seconds: float) -> None:
        clock.sleep(seconds)
        if steam._lanes["reviews"].paused_until == 0.0:
            steam._on_rate_limited("reviews", 570)

    monkeypatch.setattr(resources.time, "sleep", sleep_then_429)
    steam._throttle("reviews")
    assert clock.now - start == pytest.approx(0.1 + 300)
