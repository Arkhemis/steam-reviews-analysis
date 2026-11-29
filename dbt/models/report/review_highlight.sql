-- Two threads: each inserted block carries the review texts.
-- Merge on the shared sort key: no hash table and no spilling of clean.
{{ config(
    order_by='(app_id, rank_in_game)',
    query_settings={'max_threads': 2, 'join_algorithm': 'full_sorting_merge'},
) }}

-- Keys in sort order: otherwise clean.steam_review gets fully re-sorted.
SELECT
    t.rank_in_game,
    t.pick,

    s.recommendation_id AS recommendation_id,
    s.app_id AS app_id,
    s.review_text,
    s.language,

    s.voted_up,
    s.nb_votes_up,
    s.nb_votes_funny,
    s.weighted_vote_score,

    s.author_personaname,
    s.author_avatar,
    s.author_profile_url,
    s.author_playtime_at_review_minutes,
    s.author_last_play_ts AS author_last_play_ts,

    s.creation_ts AS created_at

FROM {{ ref('steam_review') }} AS s
INNER JOIN {{ ref('review_highlight_pick') }} AS t
    USING (app_id, recommendation_id, update_ts)
