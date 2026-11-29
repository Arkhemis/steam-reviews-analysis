# gRPC code server and image for run containers.
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/usr/local

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY orchestration ./orchestration
COPY dbt ./dbt
RUN uv sync --frozen --no-dev

# Dummy creds: `dbt parse` renders the profile but opens no connection.
RUN dbt deps --project-dir dbt --profiles-dir dbt \
 && CLICKHOUSE_USER=build CLICKHOUSE_PASSWORD=build \
    dbt parse --project-dir dbt --profiles-dir dbt

EXPOSE 4000

# The probe takes ~3 s to start Python: under 10 s, it times out as soon as the machine is loaded.
HEALTHCHECK --timeout=10s --start-period=30s --interval=10s --retries=12 \
    CMD ["dagster", "api", "grpc-health-check", "-p", "4000"]

CMD ["dagster", "code-server", "start", "-h", "0.0.0.0", "-p", "4000", \
     "-m", "orchestration.definitions"]
