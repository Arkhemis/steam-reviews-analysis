{{ config(order_by='language') }}

WITH by_language AS (

    SELECT
        language,
        sum(nb_reviews) AS nb_reviews,
        sum(nb_positive_reviews) AS nb_positive_reviews
    FROM {{ ref('language_review_score') }}
    GROUP BY 1

)

SELECT
    language,
    nb_reviews,
    nb_positive_reviews,
    round(nb_positive_reviews / nb_reviews, 4) AS pct_positive_reviews,
    round(nb_reviews / sum(nb_reviews) OVER (), 4) AS pct_of_all_reviews

FROM by_language
