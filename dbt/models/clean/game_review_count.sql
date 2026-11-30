{{ config(order_by='steam_app_id') }}

SELECT
    app_id AS steam_app_id,
    total_reviews AS nb_reviews,
    total_positive AS nb_positive_reviews,
    total_negative AS nb_negative_reviews,
    review_score,
    review_score_desc,
    checked_at AS check_ts,
    prev_total_reviews AS previous_nb_reviews,
    last_backfill_at AS last_backfill_ts,
    total_reviews_backfilled AS nb_backfilled_reviews,
    is_delisted

FROM {{ source('raw', 'steam_review_counts') }}
