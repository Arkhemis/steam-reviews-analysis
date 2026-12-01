"""Authors' profiles: request sent to GetPlayerSummaries and rows inserted, without network."""

import httpx
import pytest

from orchestration.steam.player_summaries import player_summary_rows
from orchestration.steam.resources import SteamApiError, SteamResource

KEY = "SECRETKEY123"


def steam_with_transport(handler, api_key: str | None = KEY) -> SteamResource:
    steam = SteamResource(
        api_key=api_key,
        min_interval_seconds=0,
        players_min_interval_seconds=0,
        max_retries=0,
    )
    steam.setup_for_execution(None)
    steam._client = httpx.Client(transport=httpx.MockTransport(handler))
    return steam


def test_get_player_summaries_sends_the_key_and_comma_separated_ids():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.params)
        return httpx.Response(
            200,
            json={"response": {"players": [{"steamid": "76561198000000001"}]}},
        )

    players = steam_with_transport(handler).get_player_summaries(
        [76561198000000001, 76561198000000002]
    )

    assert players == [{"steamid": "76561198000000001"}]
    assert requests[0]["key"] == KEY
    assert requests[0]["steamids"] == "76561198000000001,76561198000000002"


def test_get_player_summaries_requires_a_key():
    with pytest.raises(ValueError):
        steam_with_transport(lambda request: None, api_key=None).get_player_summaries(
            [1]
        )


def test_get_player_summaries_keeps_the_key_out_of_the_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(SteamApiError) as error:
        steam_with_transport(handler).get_player_summaries([1])

    assert KEY not in str(error.value)
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__


def test_get_player_summaries_rejects_a_response_without_players():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"response": {}})

    with pytest.raises(SteamApiError):
        steam_with_transport(handler).get_player_summaries([1])


def test_player_summary_rows_mark_deleted_accounts_with_a_null_payload():
    rows = player_summary_rows(
        [76561198000000001, 76561198000000002],
        [{"steamid": "76561198000000001", "personaname": "Gabe"}],
    )

    assert rows[0][0] == 76561198000000001
    assert '"personaname": "Gabe"' in rows[0][1]
    assert rows[1] == (76561198000000002, None)
