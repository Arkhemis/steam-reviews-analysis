-- Sorts spill from 256 MB.
{{ config(
    order_by='(app_id, recommendation_id)',
    query_settings={'max_bytes_before_external_sort': 268435456},
) }}

-- Separate table: review_highlight joins this top without carrying the texts through the windows.
-- A single read of clean: ClickHouse recomputes a CTE on every reference.
WITH dlc AS (  -- noqa: ST03

    SELECT steam_app_id
    FROM {{ ref('game_detail') }}
    WHERE app_type = 'DLC'

),

eligible_reviews AS (

    SELECT
        recommendation_id,
        app_id,
        update_ts,
        language,
        voted_up,
        nb_votes_up,
        nb_votes_funny,
        weighted_vote_score,
        has_profanity
    FROM {{ ref('steam_review') }}
    WHERE
        (
            author_playtime_at_review_minutes > 120
            -- Steam doesn't count playtime for a DLC: it comes in as NULL.
            OR (
                author_playtime_at_review_minutes IS NULL
                AND app_id IN dlc
            )
        )
        AND review_text_length_chars > {{ var('min_review_length', 20) }}
        AND NOT is_generic

),

ranked AS (

    SELECT
        recommendation_id,
        app_id,
        update_ts,
        language,
        voted_up,
        nb_votes_funny,
        has_profanity,
        row_number() OVER (
            PARTITION BY app_id, voted_up, language
            ORDER BY weighted_vote_score DESC, nb_votes_up DESC, recommendation_id ASC
        ) AS rank_in_game
    FROM eligible_reviews

),

-- The profane ones outside the top, funniest first.
crude AS (

    SELECT
        recommendation_id,
        app_id,
        update_ts,
        language,
        voted_up,
        nb_votes_funny,
        rank_in_game,
        rank_in_game > {{ var('top_n_reviews', 30) }} AND has_profanity AS is_crude_candidate,
        row_number() OVER (
            PARTITION BY app_id, voted_up, language, is_crude_candidate
            ORDER BY nb_votes_funny DESC, rank_in_game ASC
        ) AS crude_rank,
        is_crude_candidate AND crude_rank <= {{ var('top_crude_reviews', 10) }} AS is_crude
    FROM ranked
    WHERE rank_in_game <= {{ var('top_n_reviews', 30) }} OR has_profanity OR nb_votes_funny > 0

),

-- Then the funniest, excluding profane ones already picked.
funny AS (

    SELECT
        recommendation_id,
        app_id,
        update_ts,
        rank_in_game,
        is_crude,
        rank_in_game > {{ var('top_n_reviews', 30) }} AND nb_votes_funny > 0 AND NOT is_crude
            AS is_funny_candidate,
        row_number() OVER (
            PARTITION BY app_id, voted_up, language, is_funny_candidate
            ORDER BY nb_votes_funny DESC, rank_in_game ASC
        ) AS funny_rank,
        is_funny_candidate AND funny_rank <= {{ var('top_funny_reviews', 10) }} AS is_funny
    FROM crude

)

-- rank_in_game stays the helpfulness rank; `pick` says why a review is there.
SELECT
    recommendation_id,
    app_id,
    update_ts,
    rank_in_game,
    multiIf(
        rank_in_game <= {{ var('top_n_reviews', 30) }}, 'USEFUL',
        is_crude, 'CRUDE',
        'FUNNY'
    ) AS pick
FROM funny
WHERE rank_in_game <= {{ var('top_n_reviews', 30) }} OR is_crude OR is_funny
