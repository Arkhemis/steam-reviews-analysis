import csv
import sys
import tempfile
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pycountry
from dagster import AssetExecutionContext, MaterializeResult, MetadataValue, asset

from orchestration.clickhouse import ClickHouseResource
from orchestration.igdb.resources import IGDBResource

BATCH_SIZE = 1000

COVER_URL_TEMPLATE = "https://images.igdb.com/igdb/image/upload/t_720p/{image_id}.jpg"

COLUMNS = [
    "igdb_id",
    "steam_app_id",
    "name",
    "alternative_names",
    "first_release_date",
    "game_type",
    "game_status",
    "genres",
    "themes",
    "game_modes",
    "player_perspectives",
    "game_engines",
    "developers",
    "publishers",
    "porting_companies",
    "supporting_companies",
    "developer_countries",
    "parent_companies",
    "cover_url",
    "playstation_concept_ids",
    "xbox_product_ids",
]

# enum ExternalGameSource
STEAM_SOURCE = 1
MICROSOFT_SOURCE = 11
PLAYSTATION_STORE_US_SOURCE = 36

# Some dump fields exceed the default CSV limit.
csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def _read_dump(path: Path) -> Iterator[dict[str, str]]:
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        yield from csv.DictReader(f)


def _ids(raw: str | None) -> list[str]:
    return [i for i in (raw or "").strip("{}").split(",") if i]


def _labels(raw: str | None, names: dict[str, str]) -> list[str]:
    return list(dict.fromkeys(names[i] for i in _ids(raw) if i in names))


def _labels_by_id(path: Path, column: str = "name") -> dict[str, str]:
    labels = {row["id"]: row[column] for row in _read_dump(path)}
    path.unlink()
    return labels


def _external_ids_from_dump(path: Path) -> dict[int, dict[str, list[str]]]:
    """uids by source then by IGDB game, for Steam, the Microsoft Store and the PS Store."""
    sources = (STEAM_SOURCE, MICROSOFT_SOURCE, PLAYSTATION_STORE_US_SOURCE)
    mapping: dict[int, dict[str, list[str]]] = {source: {} for source in sources}
    for row in _read_dump(path):
        source = (row.get("category") or row.get("external_game_source") or "").strip()
        if not source.isdigit() or int(source) not in mapping:
            continue
        game_id = row.get("game")
        uid = (row.get("uid") or "").strip()
        if game_id is None or not uid:
            continue
        if int(source) != MICROSOFT_SOURCE and not uid.isdigit():
            continue
        mapping[int(source)].setdefault(game_id, []).append(uid)
    return mapping


def _top_parent(company_id: str, parents: dict[str, str]) -> str:
    seen = {company_id}
    while (parent := parents.get(company_id)) and parent not in seen:
        seen.add(parent)
        company_id = parent
    return company_id


def _country_alpha_2(numeric: str) -> str | None:
    country = pycountry.countries.get(numeric=numeric.zfill(3)) if numeric else None
    return country.alpha_2 if country else None


@asset(
    group_name="ingest",
    description=(
        "List of IGDB games and their steam_app_id, from the IGDB data dumps "
        "(external_games + games), enriched with alternative names, type and "
        "status, genres, themes, game modes, perspectives and engines, "
        "involved companies (role, country, group), cover, release date "
        "and PS Store and Microsoft Store ids. Inserted into "
        "raw.igdb_games."
    ),
)
def igdb_games(
    context: AssetExecutionContext,
    igdb: IGDBResource,
    clickhouse: ClickHouseResource,
) -> MaterializeResult:
    with tempfile.TemporaryDirectory(prefix="igdb_dumps_") as tmp:
        tmp_dir = Path(tmp)

        external_path = igdb.download_dump("external_games", tmp_dir)
        external_ids = _external_ids_from_dump(external_path)
        external_path.unlink()
        steam_by_game = external_ids[STEAM_SOURCE]
        context.log.info(f"IGDB: {len(steam_by_game)} games with a Steam app_id")

        alternative_names_path = igdb.download_dump("alternative_names", tmp_dir)
        alternative_names: dict[str, list[str]] = {}
        for row in _read_dump(alternative_names_path):
            if (
                row["game"] in steam_by_game
                and row["name"]
                and row["comment"] != "Windows Executable"
            ):
                alternative_names.setdefault(row["game"], []).append(row["name"])
        alternative_names_path.unlink()

        game_types = _labels_by_id(igdb.download_dump("game_types", tmp_dir), "type")
        game_statuses = _labels_by_id(
            igdb.download_dump("game_statuses", tmp_dir), "status"
        )
        genre_names = _labels_by_id(igdb.download_dump("genres", tmp_dir))
        theme_names = _labels_by_id(igdb.download_dump("themes", tmp_dir))
        game_mode_names = _labels_by_id(igdb.download_dump("game_modes", tmp_dir))
        perspective_names = _labels_by_id(
            igdb.download_dump("player_perspectives", tmp_dir)
        )
        engine_names = _labels_by_id(igdb.download_dump("game_engines", tmp_dir))

        companies_path = igdb.download_dump("companies", tmp_dir)
        company_names: dict[str, str] = {}
        company_countries: dict[str, str] = {}
        company_parents: dict[str, str] = {}
        for row in _read_dump(companies_path):
            company_names[row["id"]] = row["name"]
            if country := _country_alpha_2(row["country"]):
                company_countries[row["id"]] = country
            if row["parent"]:
                company_parents[row["id"]] = row["parent"]
        companies_path.unlink()

        involved_path = igdb.download_dump("involved_companies", tmp_dir)
        involved_companies = {
            row["id"]: (
                row["company"],
                row["developer"] == "t",
                row["publisher"] == "t",
                row["porting"] == "t",
                row["supporting"] == "t",
            )
            for row in _read_dump(involved_path)
        }
        involved_path.unlink()

        covers_path = igdb.download_dump("covers", tmp_dir)
        cover_image_ids = {
            row["id"]: row["image_id"]
            for row in _read_dump(covers_path)
            if row["image_id"]
        }
        covers_path.unlink()

        context.log.info(
            f"IGDB: {len(genre_names)} genres, {len(theme_names)} themes, "
            f"{len(engine_names)} engines, {len(company_names)} companies, "
            f"{len(involved_companies)} company↔game links, "
            f"{len(cover_image_ids)} covers"
        )

        games_path = igdb.download_dump("games", tmp_dir)

        total_games = 0
        upserted = 0
        batch: list[tuple] = []
        for row in _read_dump(games_path):
            total_games += 1
            igdb_id = row.get("id")
            steam_app_ids = steam_by_game.get(igdb_id)
            if igdb_id is None or steam_app_ids is None:
                continue

            developers: list[str] = []
            publishers: list[str] = []
            porting_companies: list[str] = []
            supporting_companies: list[str] = []
            developer_countries: list[str] = []
            parent_companies: list[str] = []
            for involved_id in _ids(row.get("involved_companies")):
                involved = involved_companies.get(involved_id)
                if involved is None:
                    continue
                company_id, is_dev, is_publisher, is_porting, is_supporting = involved
                company_name = company_names.get(company_id)
                if company_name is None:
                    continue
                if is_dev:
                    developers.append(company_name)
                    if country := company_countries.get(company_id):
                        developer_countries.append(country)
                if is_publisher:
                    publishers.append(company_name)
                if is_porting:
                    porting_companies.append(company_name)
                if is_supporting:
                    supporting_companies.append(company_name)
                parent_id = _top_parent(company_id, company_parents)
                parent_name = company_names.get(parent_id)
                if (is_dev or is_publisher) and parent_id != company_id and parent_name:
                    parent_companies.append(parent_name)

            image_id = cover_image_ids.get(row.get("cover") or "")
            cover_url = (
                COVER_URL_TEMPLATE.format(image_id=image_id) if image_id else None
            )

            released = row.get("first_release_date")
            first_release_date = date.fromisoformat(released[:10]) if released else None

            batch.extend(
                (
                    int(igdb_id),
                    int(steam_app_id),
                    row.get("name"),
                    list(dict.fromkeys(alternative_names.get(igdb_id, []))),
                    first_release_date,
                    game_types.get(row.get("game_type") or ""),
                    game_statuses.get(row.get("game_status") or ""),
                    _labels(row.get("genres"), genre_names),
                    _labels(row.get("themes"), theme_names),
                    _labels(row.get("game_modes"), game_mode_names),
                    _labels(row.get("player_perspectives"), perspective_names),
                    _labels(row.get("game_engines"), engine_names),
                    list(dict.fromkeys(developers)),
                    list(dict.fromkeys(publishers)),
                    list(dict.fromkeys(porting_companies)),
                    list(dict.fromkeys(supporting_companies)),
                    list(dict.fromkeys(developer_countries)),
                    list(dict.fromkeys(parent_companies)),
                    cover_url,
                    list(
                        dict.fromkeys(
                            external_ids[PLAYSTATION_STORE_US_SOURCE].get(igdb_id, [])
                        )
                    ),
                    list(
                        dict.fromkeys(external_ids[MICROSOFT_SOURCE].get(igdb_id, []))
                    ),
                )
                for steam_app_id in dict.fromkeys(steam_app_ids)
            )

            if len(batch) >= BATCH_SIZE:
                clickhouse.insert("igdb_games", batch, COLUMNS)
                upserted += len(batch)
                batch = []
                context.log.info(f"IGDB: {upserted} Steam games inserted")

        if batch:
            clickhouse.insert("igdb_games", batch, COLUMNS)
            upserted += len(batch)

    return MaterializeResult(
        metadata={
            "games_in_dump": MetadataValue.int(total_games),
            "games_with_steam_app_id": MetadataValue.int(len(steam_by_game)),
            "rows_upserted": MetadataValue.int(upserted),
        }
    )
