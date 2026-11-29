"""Cross-domain jobs (igdb + steam + dbt)."""

from dagster import AssetSelection, define_asset_job

# dagster-dbt surfaces the dbt tag as a tag key, with an empty value.
nlp_assets = AssetSelection.tag("nlp", "")

daily_pipeline_job = define_asset_job(
    name="daily_pipeline",
    # NLP takes hours and doesn't need to run every night.
    selection=AssetSelection.all() - nlp_assets,
    description=(
        "Full chain: IGDB -> Steam census -> backfill -> incremental "
        "-> dbt project (clean, prep, report), excluding NLP models."
    ),
)


__all__ = [
    "daily_pipeline_job",
    "nlp_assets",
]
