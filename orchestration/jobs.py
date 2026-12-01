"""Cross-domain jobs (igdb + steam + dbt)."""

from dagster import AssetSelection, define_asset_job

daily_pipeline_job = define_asset_job(
    name="daily_pipeline",
    # Out of the nightly run until steam_player_summaries_backfill has run.
    selection=AssetSelection.all() - AssetSelection.assets("steam_player_summaries"),
    description=(
        "Full chain: IGDB -> Steam census -> backfill -> incremental "
        "-> dbt project (clean, prep, report)."
    ),
)


__all__ = [
    "daily_pipeline_job",
]
