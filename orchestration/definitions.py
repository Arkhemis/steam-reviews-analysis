from dagster import Definitions, EnvVar
from dagster_dbt import DbtCliResource

from orchestration.clickhouse import ClickHouseResource
from orchestration.console_stores import definitions as console_stores
from orchestration.console_stores.resources import ConsoleStoreResource
from orchestration.dbt import definitions as dbt_steam_reviews
from orchestration.igdb import definitions as igdb
from orchestration.igdb.resources import IGDBResource
from orchestration.jobs import daily_pipeline_job
from orchestration.project import dbt_steam_reviews_project
from orchestration.schedules import daily_pipeline_schedule
from orchestration.sensors import discord_run_failure_sensor
from orchestration.steam import definitions as steam
from orchestration.steam.resources import SteamResource

defs = Definitions.merge(
    igdb.defs,
    console_stores.defs,
    steam.defs,
    dbt_steam_reviews.defs,
    Definitions(
        jobs=[daily_pipeline_job],
        schedules=[daily_pipeline_schedule],
        sensors=[discord_run_failure_sensor],
        resources={
            "clickhouse": ClickHouseResource(
                host=EnvVar("CLICKHOUSE_HOST").get_value(),
                port=EnvVar.int("CLICKHOUSE_PORT").get_value(),
                user=EnvVar("CLICKHOUSE_USER").get_value(),
                password=EnvVar("CLICKHOUSE_PASSWORD").get_value(),
            ),
            "steam": SteamResource(api_key=EnvVar("STEAM_API_KEY").get_value()),
            "console_stores": ConsoleStoreResource(),
            "igdb": IGDBResource(
                client_id=EnvVar("IGDB_CLIENT_ID").get_value(),
                client_secret=EnvVar("IGDB_CLIENT_SECRET").get_value(),
            ),
            "dbt": DbtCliResource(project_dir=dbt_steam_reviews_project),
        },
    ),
)
