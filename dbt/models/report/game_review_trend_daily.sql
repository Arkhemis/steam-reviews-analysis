-- Sorted by (app_id, review_date): the site reads one game at a time.
{{ config(order_by='(app_id, review_date)') }}

SELECT
    app_id,
    toDate(creation_ts) AS review_date,
    count() AS nb_reviews,
    countIf(voted_up) AS nb_positive_reviews,
    countIf(NOT voted_up) AS nb_negative_reviews,
    round(countIf(voted_up) / count(), 4) AS pct_positive_reviews
FROM {{ ref('steam_review') }}
GROUP BY 1, 2
