from dagster import Definitions

from orchestration.dbt.assets import (
    dbt_steam_reviews_bridge_models,
    dbt_steam_reviews_models,
)
from orchestration.dbt.jobs import (
    dbt_build_job,
    dbt_clean_job,
    dbt_full_refresh_job,
    dbt_prep_job,
    dbt_report_job,
)

defs = Definitions(
    assets=[dbt_steam_reviews_models, dbt_steam_reviews_bridge_models],
    jobs=[
        dbt_build_job,
        dbt_clean_job,
        dbt_prep_job,
        dbt_report_job,
        dbt_full_refresh_job,
    ],
)
