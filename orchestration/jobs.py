"""Cross-domain jobs (igdb + steam + dbt)."""

from dagster import AssetSelection, define_asset_job

daily_pipeline_job = define_asset_job(
    name="daily_pipeline",
    selection=AssetSelection.all(),
    description=(
        "Full chain: IGDB -> Steam census -> backfill -> incremental "
        "-> dbt project (clean, prep, report)."
    ),
)


__all__ = [
    "daily_pipeline_job",
]
