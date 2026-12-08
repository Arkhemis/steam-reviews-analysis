from dagster import Definitions, load_assets_from_modules

from orchestration.steam import (
    backfill,
    census,
    events,
    game_descriptions,
    game_details,
    incremental,
    player_summaries,
)
from orchestration.steam.jobs import (
    steam_events_full_refresh_job,
    steam_player_summaries_backfill_job,
)

defs = Definitions(
    assets=load_assets_from_modules(
        [
            census,
            backfill,
            incremental,
            events,
            game_details,
            game_descriptions,
            player_summaries,
        ]
    ),
    jobs=[steam_events_full_refresh_job, steam_player_summaries_backfill_job],
)
