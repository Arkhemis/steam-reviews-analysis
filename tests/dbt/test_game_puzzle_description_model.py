"""report.game_puzzle_description model rendered by Jinja, run in chDB (embedded ClickHouse)."""

import json
from pathlib import Path

import pytest
from chdb import session
from jinja2 import Environment, StrictUndefined

MODEL = (
    Path(__file__).resolve().parents[2]
    / "dbt"
    / "models"
    / "report"
    / "game_puzzle_description.sql"
)

# Only the columns the model reads.
UPSTREAM_DDL = [
    "CREATE DATABASE clean",
    "CREATE TABLE clean.game_description (app_id UInt32, language String, description Nullable(String)) ENGINE = Memory",
    "CREATE TABLE clean.game_detail (steam_app_id UInt32, game_name Nullable(String), app_type String, is_available Bool) ENGINE = Memory",
    "CREATE TABLE clean.game_review_count (steam_app_id UInt32, nb_reviews UInt32, is_delisted Bool) ENGINE = Memory",
]


def render_model() -> str:
    return (
        Environment(undefined=StrictUndefined)
        .from_string(MODEL.read_text())
        .render(config=lambda **kwargs: "", ref=lambda name: f"clean.{name}")
    )


@pytest.fixture
def warehouse():
    sess = session.Session()
    for stmt in UPSTREAM_DDL:
        sess.query(stmt)
    try:
        yield sess
    finally:
        sess.close()


def insert(warehouse, table: str, *rows: dict) -> None:
    warehouse.query(
        f"INSERT INTO clean.{table} FORMAT JSONEachRow\n"
        + "\n".join(json.dumps(r) for r in rows)
    )


def puzzles(warehouse) -> dict[tuple[int, str], dict]:
    result = warehouse.query(
        render_model() + "\nSETTINGS join_use_nulls = 1", "JSONEachRow"
    )
    lines = [json.loads(line) for line in str(result).splitlines() if line]
    return {(r["app_id"], r["language"]): r for r in lines}


def game(app_id: int, **overrides) -> tuple[dict, dict]:
    detail = {
        "steam_app_id": app_id,
        "game_name": f"Game {app_id}",
        "app_type": "GAME",
        "is_available": True,
    }
    counts = {"steam_app_id": app_id, "nb_reviews": 10_000, "is_delisted": False}
    for key, value in overrides.items():
        (detail if key in detail else counts)[key] = value
    return detail, counts


def words(n: int) -> str:
    return " ".join(["word"] * n)


def test_keeps_a_known_game_with_a_playable_description(warehouse):
    detail, counts = game(1, game_name="Hades")
    insert(warehouse, "game_detail", detail)
    insert(warehouse, "game_review_count", counts)
    insert(
        warehouse,
        "game_description",
        {"app_id": 1, "language": "english", "description": "L'arme " + words(98)},
    )

    row = puzzles(warehouse)[(1, "english")]

    assert row["game_name"] == "Hades"
    # "L'arme" counts as two words, like the game's tokens.
    assert row["nb_words"] == 100
    assert row["nb_reviews"] == 10_000


@pytest.mark.parametrize(
    "overrides",
    [
        {"nb_reviews": 4_999},
        {"is_delisted": True},
        {"is_available": False},
        {"app_type": "DLC"},
        {"game_name": None},
    ],
)
def test_drops_games_nobody_could_guess(warehouse, overrides):
    detail, counts = game(1, **overrides)
    insert(warehouse, "game_detail", detail)
    insert(warehouse, "game_review_count", counts)
    insert(
        warehouse,
        "game_description",
        {"app_id": 1, "language": "english", "description": words(100)},
    )

    assert puzzles(warehouse) == {}


@pytest.mark.parametrize(
    "nb_words, kept", [(59, False), (60, True), (450, True), (451, False)]
)
def test_description_length_bounds(warehouse, nb_words, kept):
    detail, counts = game(1)
    insert(warehouse, "game_detail", detail)
    insert(warehouse, "game_review_count", counts)
    insert(
        warehouse,
        "game_description",
        {"app_id": 1, "language": "french", "description": words(nb_words)},
    )

    assert ((1, "french") in puzzles(warehouse)) is kept


def test_game_without_details_or_review_count_is_dropped(warehouse):
    insert(
        warehouse,
        "game_description",
        {"app_id": 1, "language": "english", "description": words(100)},
    )

    assert puzzles(warehouse) == {}
