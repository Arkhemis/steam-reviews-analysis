{{ config(order_by='steam_app_id') }}

-- quantileExactInclusive interpolates like PERCENTILE_CONT.
-- LT01: sqlfluff misreads the parametric aggregate syntax.
SELECT
    app_id AS steam_app_id,
    quantileExactInclusive(0.5)(author_playtime_forever_minutes)  -- noqa: LT01
        AS median_playtime_forever_minutes,
    avg(toUInt8(primarily_steam_deck)) AS pct_steam_deck_reviews,
    avg(toUInt8(refunded)) AS pct_refunded_reviews
FROM {{ ref('steam_review') }}
GROUP BY ALL
