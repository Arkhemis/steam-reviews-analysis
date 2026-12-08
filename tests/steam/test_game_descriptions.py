"""Game descriptions: rows inserted from a GetItems response, without network."""

from dagster import build_asset_context

from orchestration.steam.game_descriptions import (
    SteamGameDescriptionsConfig,
    description_rows,
    steam_game_descriptions,
)


def test_description_rows_keep_the_bbcode_per_game_and_language():
    rows = description_rows(
        [620, 1145360],
        "french",
        [
            {
                "id": 1145360,
                "full_description_bbcode": "[p]Hades est un rogue-like[/p]",
            },
            {"id": 620, "full_description_bbcode": "Portal 2 nous vient"},
        ],
    )

    assert rows == [
        (620, "french", "Portal 2 nous vient"),
        (1145360, "french", "[p]Hades est un rogue-like[/p]"),
    ]


def test_description_rows_mark_a_missing_description_with_null():
    rows = description_rows(
        [10, 20, 30],
        "english",
        [{"id": 10}, {"id": 20, "full_description_bbcode": ""}],
    )

    assert rows == [(10, "english", None), (20, "english", None), (30, "english", None)]


class FakeClickHouse:
    def __init__(self, app_ids: list[int]) -> None:
        self.app_ids = app_ids
        self.inserted: list[tuple] = []

    def query(self, sql, parameters=None):
        return [{"app_id": app_id} for app_id in self.app_ids]

    def insert(self, table, rows, column_names):
        self.inserted.extend(rows)


class FakeSteam:
    def __init__(self, failing_language: str | None = None) -> None:
        self.failing_language = failing_language

    def get_store_items(self, app_ids, data_request, language="english"):
        if language == self.failing_language:
            raise RuntimeError("503")
        return [
            {"id": app_id, "full_description_bbcode": f"{language} {app_id}"}
            for app_id in app_ids
        ]


def run_asset(steam: FakeSteam, clickhouse: FakeClickHouse):
    return steam_game_descriptions.op.compute_fn.decorated_fn(
        context=build_asset_context(),
        config=SteamGameDescriptionsConfig(),
        steam=steam,
        clickhouse=clickhouse,
    )


def test_a_game_languages_are_written_together():
    clickhouse = FakeClickHouse([620])

    run_asset(FakeSteam(), clickhouse)

    assert clickhouse.inserted == [
        (620, "english", "english 620"),
        (620, "french", "french 620"),
    ]


def test_nothing_is_written_when_one_language_fails():
    clickhouse = FakeClickHouse([620])

    result = run_asset(FakeSteam(failing_language="french"), clickhouse)

    assert clickhouse.inserted == []
    assert result.metadata["batches_failed"].value == 1


def test_english_is_always_fetched():
    clickhouse = FakeClickHouse([620])

    steam_game_descriptions.op.compute_fn.decorated_fn(
        context=build_asset_context(),
        config=SteamGameDescriptionsConfig(languages=["french"]),
        steam=FakeSteam(),
        clickhouse=clickhouse,
    )

    assert [language for _, language, _ in clickhouse.inserted] == ["english", "french"]
