"""Store pages: request sent to GetItems and parsing of its response, without network."""

import json

import httpx
import pytest

from orchestration.steam.resources import SteamApiError, SteamResource


def steam_with_transport(handler) -> SteamResource:
    steam = SteamResource(min_interval_seconds=0)
    steam.setup_for_execution(None)
    steam._client = httpx.Client(transport=httpx.MockTransport(handler))
    return steam


def test_get_store_items_sends_every_id_with_a_country():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.url.params["input_json"]))
        return httpx.Response(200, json={"response": {"store_items": [{"id": 730}]}})

    items = steam_with_transport(handler).get_store_items(
        [730, 570], {"include_basic_info": True}
    )

    assert items == [{"id": 730}]
    assert requests[0]["ids"] == [{"appid": 730}, {"appid": 570}]
    # Without country_code, Steam returns an empty response.
    assert requests[0]["context"] == {"language": "english", "country_code": "US"}
    assert requests[0]["data_request"] == {"include_basic_info": True}


def test_get_store_items_asks_for_one_language():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.url.params["input_json"]))
        return httpx.Response(200, json={"response": {"store_items": []}})

    steam_with_transport(handler).get_store_items(
        [620], {"include_full_description": True}, language="french"
    )

    assert requests[0]["context"]["language"] == "french"


def test_get_store_items_rejects_an_empty_response_without_retrying():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"response": {}})

    with pytest.raises(SteamApiError):
        steam_with_transport(handler).get_store_items([730], {})
    assert len(calls) == 1
