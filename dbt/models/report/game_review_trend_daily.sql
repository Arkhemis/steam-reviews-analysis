-- Sorted by (app_id, review_date): the site reads one game at a time.
{{ config(order_by='(app_id, review_date)') }}

SELECT
    app_id,
    toDate(creation_ts) AS review_date,
    count() AS total_reviews,
    countIf(voted_up) AS total_positive,
    countIf(NOT voted_up) AS total_negative,
    round(countIf(voted_up) / count(), 4) AS pct_positive
FROM {{ ref('steam_review') }}
GROUP BY 1, 2
