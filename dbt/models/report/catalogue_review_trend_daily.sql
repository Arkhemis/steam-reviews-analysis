{{ config(order_by='review_date') }}

-- Qualified, otherwise ClickHouse reads the alias sum(nb_reviews).
SELECT
    t.review_date AS review_date,
    count() AS nb_reviewed_games,
    sum(t.nb_reviews) AS nb_reviews,
    sum(t.nb_positive_reviews) AS nb_positive_reviews,
    sum(t.nb_negative_reviews) AS nb_negative_reviews,
    round(
        sum(t.nb_positive_reviews) / nullIf(sum(t.nb_reviews), 0),
        4
    ) AS pct_positive_reviews
FROM {{ ref('game_review_trend_daily') }} AS t
GROUP BY t.review_date
