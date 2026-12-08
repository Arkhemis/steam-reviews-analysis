"""clean.game_description model rendered by Jinja, run in chDB (embedded ClickHouse)."""

import json
from pathlib import Path

import pytest
from chdb import session
from jinja2 import Environment, StrictUndefined

from tests.conftest import raw_ddl

MODEL = (
    Path(__file__).resolve().parents[2]
    / "dbt"
    / "models"
    / "clean"
    / "game_description.sql"
)


def render_model() -> str:
    return (
        Environment(undefined=StrictUndefined)
        .from_string(MODEL.read_text())
        .render(
            config=lambda **kwargs: "",
            source=lambda schema, table: f"{schema}.{table}",
        )
    )


@pytest.fixture
def warehouse():
    sess = session.Session()
    for stmt in raw_ddl("raw"):
        sess.query(stmt)
    try:
        yield sess
    finally:
        sess.close()


def descriptions(warehouse, *rows) -> dict[tuple[int, str], str | None]:
    """Rows: game, language, BBCode."""
    warehouse.query(
        "INSERT INTO raw.steam_game_descriptions FORMAT JSONEachRow\n"
        + "\n".join(
            json.dumps({"app_id": a, "language": l, "description_bbcode": d})
            for a, l, d in rows
        )
    )
    # Same settings as the dbt profile.
    result = warehouse.query(
        render_model() + "\nSETTINGS final = 1, join_use_nulls = 1", "JSONEachRow"
    )
    lines = [json.loads(line) for line in str(result).splitlines() if line]
    return {(r["app_id"], r["language"]): r["description"] for r in lines}


def test_bbcode_becomes_one_paragraph_per_line(warehouse):
    bbcode = (
        '[img src="{STEAM_APP_IMAGE}/extras/a.gif" width="600"][/img]\r\n'
        "[h2]About[/h2][p]Hades is a [b]rogue-like[/b]\t\t dungeon crawler.[/p]\r\n\r\n"
        "[list][*]Fast action[/*][*][url=https://x.y]Story[/url][/*][/list]"
    )

    rows = descriptions(warehouse, (1145360, "english", bbcode))

    assert rows[(1145360, "english")] == (
        "About\nHades is a rogue-like dungeon crawler.\nFast action\nStory"
    )


def test_bracketed_words_stay_in_the_text(warehouse):
    rows = descriptions(warehouse, (1, "english", "[p][Story] A tale[/p]"))

    assert rows[(1, "english")] == "[Story] A tale"


def test_english_fallback_is_not_a_translation(warehouse):
    rows = descriptions(
        warehouse,
        (620, "english", "Portal 2 draws from"),
        (620, "french", "Portal 2 nous vient"),
        (413150, "english", "Stardew Valley is"),
        (413150, "french", "Stardew Valley is"),
    )

    assert rows == {
        (620, "english"): "Portal 2 draws from",
        (620, "french"): "Portal 2 nous vient",
        (413150, "english"): "Stardew Valley is",
    }


def test_translation_kept_while_english_is_not_fetched(warehouse):
    rows = descriptions(warehouse, (10, "french", "Un texte"))

    assert rows == {(10, "french"): "Un texte"}


def test_missing_or_image_only_descriptions(warehouse):
    rows = descriptions(
        warehouse,
        (1, "english", None),
        (2, "english", '[img src="a.png"][/img]'),
    )

    assert rows == {(2, "english"): None}


def test_escaped_brackets_are_text_but_escaped_tags_are_dropped(warehouse):
    # Hades in French, as Steam returns it.
    bbcode = "\\[B]Hades\\[/b] est un rogue-like. \\[Humor] et \\[18+]"

    rows = descriptions(warehouse, (1145360, "french", bbcode))

    assert rows[(1145360, "french")] == "Hades est un rogue-like. [Humor] et [18+]"


def test_uppercase_tags_are_dropped(warehouse):
    rows = descriptions(
        warehouse, (1, "english", "[B]Features[/B][LIST][*]Co-op[/LIST]")
    )

    assert rows[(1, "english")] == "Features\nCo-op"


def test_an_unclosed_image_keeps_the_text_after_it(warehouse):
    bbcode = '[img src="a.png"][p]Story text[/p][video mp4=x][/video]'

    rows = descriptions(warehouse, (1, "english", bbcode))

    assert rows[(1, "english")] == '[img src="a.png"]\nStory text'
