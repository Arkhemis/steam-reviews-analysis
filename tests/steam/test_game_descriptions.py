"""Game descriptions: rows inserted from a GetItems response, without network."""

from orchestration.steam.game_descriptions import description_rows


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
