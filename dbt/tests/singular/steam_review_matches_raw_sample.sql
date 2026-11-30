-- Over 20 randomly drawn games, clean keeps the latest version of each review from raw.
-- depends_on: {{ ref('steam_review') }}, {{ source('raw', 'steam_reviews') }}, {{ source('raw', 'steam_review_counts') }}
{{ config(
    tags=['weekly'],
    meta={'dagster': {'ref': {'name': 'steam_review'}}},
) }}

{% if is_weekly_test_run() and execute %}

    {% set sample_query %}
        SELECT app_id
        FROM {{ source('raw', 'steam_review_counts') }}
        WHERE total_reviews > 0
        -- A different sample each day, the same all day long
        ORDER BY lower(hex(MD5(concat(toString(app_id), '{{ run_started_at.date() }}'))))
        LIMIT 20
    {% endset %}
    {% set app_ids = run_query(sample_query).columns[0].values() | join(', ') %}

    WITH expected AS (

        SELECT
            app_id,
            recommendation_id,
            toDateTime(max(timestamp_updated), 'UTC') AS update_ts
        FROM {{ source('raw', 'steam_reviews') }}
        WHERE app_id IN ({{ app_ids or 'NULL' }})
        GROUP BY ALL

    ),

    actual AS (

        SELECT
            app_id,
            recommendation_id,
            update_ts
        FROM {{ ref('steam_review') }}
        WHERE app_id IN ({{ app_ids or 'NULL' }})

    ),

    missing AS (

        SELECT * FROM expected
        EXCEPT ALL
        SELECT * FROM actual

    ),

    unexpected AS (

        SELECT * FROM actual
        EXCEPT ALL
        SELECT * FROM expected

    )

    SELECT
        'missing from clean' AS issue,
        *
    FROM missing
    UNION ALL
    SELECT
        'unexpected in clean' AS issue,
        *
    FROM unexpected

{% else %}

    SELECT 1 WHERE FALSE

{% endif %}
