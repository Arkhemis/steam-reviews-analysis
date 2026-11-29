{{ config(order_by='(window_name, app_id)') }}

-- Anchored on the latest ingested date: ingestion can fall behind.
WITH bounds AS (

    SELECT max(review_date) AS latest
    FROM {{ ref('game_review_trend_daily') }}

),

windows AS (

    SELECT
        'WEEK' AS window_name,
        latest - 6 AS start_date,
        latest AS end_date
    FROM bounds

    UNION ALL

    SELECT
        'PREVIOUS_WEEK' AS window_name,
        latest - 13 AS start_date,
        latest - 7 AS end_date
    FROM bounds

    UNION ALL

    SELECT
        'MONTH' AS window_name,
        latest - 29 AS start_date,
        latest AS end_date
    FROM bounds

    UNION ALL

    SELECT
        'PREVIOUS_MONTH' AS window_name,
        latest - 59 AS start_date,
        latest - 30 AS end_date
    FROM bounds

    UNION ALL

    SELECT
        'YEAR_TO_DATE' AS window_name,
        toStartOfYear(latest) AS start_date,
        latest AS end_date
    FROM bounds

)

SELECT
    w.window_name,
    t.app_id,
    w.start_date,
    w.end_date,
    sum(t.nb_reviews) AS nb_reviews,
    sum(t.nb_positive_reviews) AS nb_positive_reviews,
    round(
        sum(t.nb_positive_reviews) / nullIf(sum(t.nb_reviews), 0),
        4
    ) AS pct_positive_reviews
-- Five windows: a filtered product, since a join on an inequality alone isn't possible.
FROM {{ ref('game_review_trend_daily') }} AS t
CROSS JOIN windows AS w
WHERE t.review_date BETWEEN w.start_date AND w.end_date
GROUP BY w.window_name, t.app_id, w.start_date, w.end_date
