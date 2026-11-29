-- The site reads this model one game page at a time: sorted by app_id.
{{ config(order_by='(app_id, language)') }}

WITH by_language AS (

    SELECT
        app_id,
        ifNull(language, 'unknown') AS language,
        count() AS nb_reviews,
        countIf(voted_up) AS nb_positive_reviews
    FROM {{ ref('steam_review') }}
    GROUP BY 1, 2

)

SELECT
    app_id,
    language,
    nb_reviews,
    nb_positive_reviews,
    round(nb_positive_reviews / nb_reviews, 4) AS pct_positive_reviews,
    round(
        nb_reviews / sum(nb_reviews) OVER (PARTITION BY app_id), 4
    ) AS pct_of_game_reviews

FROM by_language
