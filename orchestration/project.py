"""Loaded in isolation by `dagster-dbt project prepare-and-package`."""

from pathlib import Path

from dagster_dbt import DbtProject

REPO_ROOT = Path(__file__).resolve().parent.parent

dbt_steam_reviews_project = DbtProject(
    project_dir=REPO_ROOT / "dbt",
    profiles_dir=REPO_ROOT / "dbt",
)

# In prod, the manifest is built when the code server starts.
dbt_steam_reviews_project.prepare_if_dev()

__all__ = ["dbt_steam_reviews_project"]
