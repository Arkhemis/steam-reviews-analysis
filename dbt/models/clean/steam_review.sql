-- full_refresh=false: rebuilding would double disk usage for the duration of the build.
-- final = 0: this table's deduplication is enough.
-- exception N6: app_id is a sort key column, which ClickHouse cannot rename, and the table is too large to rebuild.
-- max_memory_usage = 0: the query's counter overestimates; max_server_memory_usage remains the safeguard.
{{ config(
    materialized='incremental',
    incremental_strategy='append',
    engine='ReplacingMergeTree(review_version)',
    order_by='(app_id, recommendation_id)',
    settings={'enable_block_number_column': 1, 'enable_block_offset_column': 1},
    query_settings={'final': 0, 'max_memory_usage': 0},
    on_schema_change='append_new_columns',
    full_refresh=false,
    contract={'enforced': true},
) }}

{% if is_incremental() %}

-- 2 days of margin: re-read versions get merged.
{% set since_query %}
    SELECT toString(max(load_ts) - INTERVAL 2 DAY) FROM {{ this }} SETTINGS final = 0
{% endset %}
{% set since = run_query(since_query).columns[0].values()[0] if execute else '1970-01-01' %}
{{ steam_review_parse(source('raw', 'steam_reviews'), where="loaded_at > '" ~ since ~ "'") }}

{% else %}

    {{ steam_review_parse(source('raw', 'steam_reviews')) }}

{% endif %}
