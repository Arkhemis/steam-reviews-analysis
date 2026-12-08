"""HTTP client for the Steam APIs, one throttle per endpoint."""

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import httpx
from dagster import ConfigurableResource, InitResourceContext, get_dagster_logger
from pydantic import PrivateAttr

# Beyond ~250 ids, the URL is too long (400).
STORE_ITEMS_URL = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/"
STORE_HOME_URL = "https://store.steampowered.com/"
PLAYER_SUMMARIES_URL = "https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/"
# GetPlayerSummaries' cap per request.
PLAYER_SUMMARIES_BATCH_SIZE = 100

Lane = Literal["default", "items", "reviews", "players"]


@dataclass
class _LaneState:
    interval: float
    next_slot_ts: float = 0.0
    paused_until: float = 0.0


class SteamApiError(Exception):
    """Permanent error (4xx other than 429, or `success` != 1), never retried."""

    def __init__(self, app_id: int, success: Any, err_msg: str) -> None:
        super().__init__(f"app_id={app_id}: success={success} ({err_msg})")
        self.app_id = app_id
        self.success = success
        self.err_msg = err_msg

    @classmethod
    def from_response(cls, app_id: int, resp: httpx.Response) -> "SteamApiError":
        # `success` 42: no announcements hub; 8: incomplete parameters.
        try:
            body = resp.json()
        except ValueError:
            body = {}
        return cls(
            app_id,
            body.get("success", f"HTTP {resp.status_code}"),
            body.get("err_msg", resp.reason_phrase),
        )


class SteamResource(ConfigurableResource):
    # Only the Web API (GetPlayerSummaries) requires a key.
    api_key: str | None = None
    min_interval_seconds: float = 0.1
    rate_limit_pause_seconds: float = 300.0
    items_min_interval_seconds: float = 1.3
    # GetItems' 429 doesn't block the IP.
    items_rate_limit_pause_seconds: float = 5.0
    # The Web API key is capped at 100,000 calls a day, but in practice holds
    # about one call every 10 s: faster, 429s throttle down to that rate anyway.
    players_min_interval_seconds: float = 10.0
    players_rate_limit_pause_seconds: float = 3600.0
    max_retries: int = 7
    backoff_base_seconds: float = 2.0
    request_timeout_seconds: float = 20.0

    _client: httpx.Client = PrivateAttr()
    _lock: threading.Lock = PrivateAttr()
    _lanes: dict[str, _LaneState] = PrivateAttr()

    def setup_for_execution(self, context: InitResourceContext) -> None:
        self._client = httpx.Client(timeout=self.request_timeout_seconds)
        self._lock = threading.Lock()
        self._lanes = {
            "default": _LaneState(self.min_interval_seconds),
            "items": _LaneState(self.items_min_interval_seconds),
            "reviews": _LaneState(self.min_interval_seconds),
            "players": _LaneState(self.players_min_interval_seconds),
        }

    def _redact(self, text: object) -> str:
        """The key travels in the URL, which httpx errors quote."""
        text = str(text)
        return text.replace(self.api_key, "***") if self.api_key else text

    def _throttle(self, lane: Lane) -> None:
        while True:
            with self._lock:
                state = self._lanes[lane]
                now = time.monotonic()
                start_at = max(now, state.next_slot_ts)
                state.next_slot_ts = start_at + state.interval
            wait = start_at - now
            if wait > 0:
                time.sleep(wait)
            # A 429 may have hit during the wait.
            with self._lock:
                if time.monotonic() >= self._lanes[lane].paused_until:
                    return

    def _on_rate_limited(self, lane: Lane, app_id: int) -> None:
        # The 429 applies to the whole IP: the endpoint freezes for all threads.
        pause = {
            "items": self.items_rate_limit_pause_seconds,
            "players": self.players_rate_limit_pause_seconds,
        }.get(lane, self.rate_limit_pause_seconds)
        with self._lock:
            state = self._lanes[lane]
            now = time.monotonic()
            # In-flight requests don't restart the pause.
            if now < state.paused_until:
                return
            state.paused_until = now + pause
            state.next_slot_ts = max(state.next_slot_ts, state.paused_until)
        get_dagster_logger().warning(
            f"app_id={app_id}: 429 on {lane}, pausing {pause:.0f}s"
        )

    def _get(
        self,
        url: str,
        params: dict[str, Any],
        *,
        app_id: int,
        lane: Lane = "default",
        read: Callable[[httpx.Response], Any] = httpx.Response.json,
    ) -> Any:
        logger = get_dagster_logger()
        attempt = 0
        while True:
            self._throttle(lane)
            try:
                resp = self._client.get(url, params=params)
                if resp.status_code == 429:
                    raise httpx.HTTPStatusError(
                        "429 Too Many Requests", request=resp.request, response=resp
                    )
                if 400 <= resp.status_code < 500:
                    raise SteamApiError.from_response(app_id, resp)
                # raise_for_status also raises on a 3xx, which `read` interprets.
                if not resp.is_redirect:
                    resp.raise_for_status()
                return read(resp)
            except (httpx.TransportError, httpx.HTTPStatusError, ValueError) as exc:
                attempt += 1
                rate_limited = (
                    isinstance(exc, httpx.HTTPStatusError)
                    and exc.response.status_code == 429
                )
                # Even when giving up: the next call must wait for the pause.
                if rate_limited:
                    self._on_rate_limited(lane, app_id)
                if attempt > self.max_retries:
                    logger.error(
                        f"app_id={app_id}: giving up after {self.max_retries} retries ({self._redact(exc)})"
                    )
                    raise
                if rate_limited:
                    # No sleep here: the next slot falls after the pause.
                    continue
                delay = self.backoff_base_seconds**attempt
                logger.warning(
                    f"app_id={app_id}: error ({self._redact(exc)}); retry {attempt}/{self.max_retries} in {delay:.0f}s"
                )
                time.sleep(delay)

    def get_all_reviews(
        self,
        app_id: int,
        num_per_page: int = 100,
        language: str = "all",
        cursor: str = "*",
    ) -> dict[str, Any]:
        data = self._get(
            "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/",
            {
                "appid": app_id,
                "num_per_page": num_per_page,
                "languages[0]": language,
                "purchase_type": 1,  # all
                "filter": 2,  # updated
                "filter_offtopic_activity": False,  # includes review bombing
                "cursor": cursor,
            },
            app_id=app_id,
            lane="reviews",
        )
        return data.get("response", {})

    def is_removed_from_store(self, app_id: int) -> bool:
        """Page deleted: it redirects to the home page (blocked in the country, it stays at 200)."""
        return self._get(
            f"{STORE_HOME_URL}app/{app_id}/",
            {},
            app_id=app_id,
            read=lambda resp: (
                resp.is_redirect and resp.headers.get("location") == STORE_HOME_URL
            ),
        )

    def get_events(
        self,
        app_id: int,
        count: int = 100,
        offset: int = 0,
        language: str = "english",
    ) -> dict[str, Any]:
        data = self._get(
            "https://store.steampowered.com/events/ajaxgetpartnereventspageable/",
            {
                "appid": app_id,
                "offset": offset,
                "count": count,
                "l": language,
            },
            app_id=app_id,
        )
        if data.get("success") != 1:
            raise SteamApiError(app_id, data.get("success"), data.get("err_msg", ""))
        return data

    def get_store_items(
        self,
        app_ids: list[int],
        data_request: dict[str, bool],
        language: str = "english",
        country_code: str = "US",
    ) -> list[dict[str, Any]]:
        """Texts come in `language` only: Steam ignores a list of languages."""
        data = self._get(
            STORE_ITEMS_URL,
            {
                "input_json": json.dumps(
                    {
                        "ids": [{"appid": app_id} for app_id in app_ids],
                        "context": {
                            "language": language,
                            "country_code": country_code,
                        },
                        "data_request": data_request,
                    }
                )
            },
            app_id=app_ids[0],
            lane="items",
        )
        items = data.get("response", {}).get("store_items")
        if items is None:
            raise SteamApiError(app_ids[0], "HTTP 200", "response without store_items")
        return items

    def get_player_summaries(self, steamids: list[int]) -> list[dict[str, Any]]:
        """Public profiles of up to 100 players; deleted accounts are missing from the response."""
        if not self.api_key:
            raise ValueError("STEAM_API_KEY is not set")
        try:
            data = self._get(
                PLAYER_SUMMARIES_URL,
                {
                    "key": self.api_key,
                    "steamids": ",".join(str(steamid) for steamid in steamids),
                },
                app_id=0,
                lane="players",
            )
        except httpx.HTTPError as exc:
            # The original exception quotes the URL, key included.
            raise SteamApiError(0, "HTTP error", self._redact(exc)) from None
        players = data.get("response", {}).get("players")
        if players is None:
            raise SteamApiError(0, "HTTP 200", "response without players")
        return players
