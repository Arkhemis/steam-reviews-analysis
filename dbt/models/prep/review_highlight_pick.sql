-- Sorts spill from 256 MB.
{{ config(
    order_by='(app_id, recommendation_id)',
    query_settings={'max_bytes_before_external_sort': 268435456},
) }}

-- Separate table: review_highlight joins this top without carrying the texts through the windows.
-- ST03: dlc is only read through IN, which sqlfluff doesn't see.
WITH dlc AS (  -- noqa: ST03

    SELECT steam_app_id
    FROM {{ ref('game_detail') }}
    WHERE app_type = 'DLC'

),

-- A single read of clean: ClickHouse recomputes a CTE on every reference.
ranked_reviews AS (

    SELECT
        recommendation_id,
        app_id,
        update_ts,
        author_steamid,
        language,
        voted_up,
        nb_votes_funny,
        has_profanity,
        row_number() OVER (
            PARTITION BY app_id, voted_up, language
            ORDER BY weighted_vote_score DESC, nb_votes_up DESC, recommendation_id ASC
        ) AS rank_in_game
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
        AND review_text_length > {{ var('min_review_length', 20) }}
        AND NOT is_generic

),

-- The profane ones outside the top, funniest first.
crude_flagged_reviews AS (

    SELECT
        *,
        rank_in_game > {{ var('top_n_reviews', 30) }} AND has_profanity AS is_crude_candidate,
        row_number() OVER (
            PARTITION BY app_id, voted_up, language, is_crude_candidate
            ORDER BY nb_votes_funny DESC, rank_in_game ASC
        ) AS crude_rank,
        is_crude_candidate AND crude_rank <= {{ var('top_crude_reviews', 10) }} AS is_crude
    FROM ranked_reviews
    WHERE rank_in_game <= {{ var('top_n_reviews', 30) }} OR has_profanity OR nb_votes_funny > 0

),

-- Then the funniest, excluding profane ones already picked.
funny_flagged_reviews AS (

    SELECT
        *,
        rank_in_game > {{ var('top_n_reviews', 30) }} AND nb_votes_funny > 0 AND NOT is_crude
            AS is_funny_candidate,
        row_number() OVER (
            PARTITION BY app_id, voted_up, language, is_funny_candidate
            ORDER BY nb_votes_funny DESC, rank_in_game ASC
        ) AS funny_rank,
        is_funny_candidate AND funny_rank <= {{ var('top_funny_reviews', 10) }} AS is_funny
    FROM crude_flagged_reviews

)

-- rank_in_game stays the helpfulness rank; `pick` says why a review is there.
SELECT
    recommendation_id,
    app_id,
    update_ts,
    author_steamid,
    rank_in_game,
    multiIf(
        rank_in_game <= {{ var('top_n_reviews', 30) }}, 'USEFUL',
        is_crude, 'CRUDE',
        'FUNNY'
    ) AS pick
FROM funny_flagged_reviews
WHERE rank_in_game <= {{ var('top_n_reviews', 30) }} OR is_crude OR is_funny
