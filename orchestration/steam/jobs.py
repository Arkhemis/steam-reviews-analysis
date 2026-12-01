import dagster as dg

from orchestration.steam.events import SteamEventsConfig
from orchestration.steam.player_summaries import SteamPlayerSummariesConfig

steam_events_full_refresh_job = dg.define_asset_job(
    name="steam_events_full_refresh",
    selection=dg.AssetSelection.assets("steam_events"),
    description="Rescans the full history of Steam announcements.",
    config=dg.RunConfig(ops={"steam_events": SteamEventsConfig(full_refresh=True)}),
)

# ~48,000 calls at 1 request/s: about 13 h, under the key's 100,000 calls a day.
steam_player_summaries_backfill_job = dg.define_asset_job(
    name="steam_player_summaries_backfill",
    selection=dg.AssetSelection.assets("steam_player_summaries"),
    description="Fetches the profile of every displayed review author, uncapped.",
    config=dg.RunConfig(
        ops={
            "steam_player_summaries": SteamPlayerSummariesConfig(max_players=5_000_000)
        }
    ),
)


__all__ = [
    "steam_events_full_refresh_job",
    "steam_player_summaries_backfill_job",
]
