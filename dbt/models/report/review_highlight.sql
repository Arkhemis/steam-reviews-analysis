-- Two threads: each inserted block carries the review texts.
-- Merge on the shared sort key: no hash table and no spilling of clean.
{{ config(
    order_by='(app_id, rank_in_game)',
    query_settings={'max_threads': 2, 'join_algorithm': 'full_sorting_merge'},
) }}

-- Keys in sort order: otherwise clean.steam_review gets fully re-sorted.
SELECT
    p.rank_in_game,
    p.pick,

    s.recommendation_id AS recommendation_id,
    s.app_id AS app_id,
    s.review_text,
    s.language,

    s.voted_up,
    s.nb_votes_up,
    s.nb_votes_funny,
    s.weighted_vote_score,

    s.author_steamid,
    -- GetAppReviews no longer sends the author's profile: the review's copy only fills older reviews.
    coalesce(p.personaname, s.author_personaname) AS author_personaname,
    coalesce(p.avatar, s.author_avatar) AS author_avatar,
    coalesce(p.profile_url, s.author_profile_url) AS author_profile_url,
    s.author_playtime_at_review_minutes,
    s.author_last_play_ts,

    s.creation_ts

FROM {{ ref('steam_review') }} AS s
INNER JOIN {{ ref('review_highlight_author') }} AS p
    USING (app_id, recommendation_id, update_ts)
