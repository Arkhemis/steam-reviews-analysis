#!/usr/bin/env bash
# Run by /usr/local/bin/deploy (see cloud-init.yaml), after pulling this repo.
set -euo pipefail
git -C ~/apps/steam-reviews-website pull --ff-only
cd ~/apps/steam-reviews-analysis
# Dagster run containers (auto_remove: false, see dagster.yaml) each hold on to
# the image of the deployment that launched them: 1.8 GB per image, disk full
# on 2026-11-24. Purged before the build to leave it room.
docker container prune -f --filter label=dagster/run_id --filter until=336h >/dev/null || true
docker image prune -af >/dev/null || true
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
# The legacy builder stacks one cache layer per deployment (39 GB on 2026-09-28).
docker builder prune -af >/dev/null || true
