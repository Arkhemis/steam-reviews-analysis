{{ config(order_by='(window_name, category, language, rank)') }}

-- Anchored on the latest ingested date, like game_window_score.
-- exception S3: a scalar is computed once and filters steam_review as a constant, without a join.
WITH (SELECT max(review_date) FROM {{ ref('game_review_trend_daily') }}) AS latest,

windows AS (

    SELECT
        'WEEK' AS window_name,
        latest - 6 AS start_date,
        latest AS end_date

    UNION ALL

    SELECT
        'MONTH' AS window_name,
        latest - 29 AS start_date,
        latest AS end_date

),

-- A single read for both windows; the text is only read for the winners.
recent_reviews AS (

    SELECT
        recommendation_id,
        app_id,
        language,
        nb_votes_up,
        nb_votes_funny,
        weighted_vote_score,
        creation_ts,
        arrayJoin(['FUNNY', 'HELPFUL']) AS category
    FROM {{ ref('steam_review') }}
    WHERE
        -- Start of the MONTH window, the wider one
        creation_ts >= latest - 29
        AND review_text_length > {{ var('min_review_length', 20) }}
        AND NOT is_generic

        -- Also discards negative nb_votes_funny (uint32 from the API).
        AND (nb_votes_funny > 0 OR nb_votes_up > 0)

),

candidates AS (

    SELECT
        w.window_name AS window_name,
        r.category AS category,
        r.language AS language,
        r.app_id AS app_id,
        r.recommendation_id AS recommendation_id,
        r.nb_votes_up AS nb_votes_up,

        if(
            r.category = 'FUNNY',
            toDecimal128(r.nb_votes_funny, 20),
            r.weighted_vote_score
        ) AS primary_score

    FROM recent_reviews AS r
    CROSS JOIN windows AS w
    WHERE
        toDate(r.creation_ts) BETWEEN w.start_date AND w.end_date
        AND (
            (r.category = 'FUNNY' AND r.nb_votes_funny > 0)
            OR (r.category = 'HELPFUL' AND r.nb_votes_up > 0)
        )

),

-- One review per game, otherwise a heavily reviewed game takes the whole podium.
best_per_game AS (

    SELECT *
    FROM candidates
    QUALIFY
        row_number() OVER (
            PARTITION BY window_name, category, language, app_id
            ORDER BY primary_score DESC, nb_votes_up DESC, recommendation_id ASC
        ) = 1

),

podium AS (

    SELECT
        *,
        row_number() OVER (
            PARTITION BY window_name, category, language
            ORDER BY primary_score DESC, nb_votes_up DESC, recommendation_id ASC
        ) AS rank
    FROM best_per_game
    QUALIFY rank <= {{ var('top_n_window_reviews', 5) }}

),

-- ST03: only read through IN, which sqlfluff doesn't see.
winner_keys AS (  -- noqa: ST03

    SELECT
        app_id,
        recommendation_id
    FROM podium

),

-- IN on the sort key: only the winners' granules are read.
winner_reviews AS (

    SELECT
        recommendation_id,
        app_id,
        review_text,
        voted_up,
        nb_votes_up,
        nb_votes_funny,
        weighted_vote_score,
        author_steamid,
        author_personaname,
        author_avatar,
        author_playtime_at_review_minutes,
        creation_ts
    FROM {{ ref('steam_review') }}
    WHERE
        (app_id, recommendation_id) IN winner_keys

),

-- ST03: only read through IN, which sqlfluff doesn't see.
winner_authors AS (  -- noqa: ST03

    SELECT author_steamid
    FROM winner_reviews

),

-- IN on the sort key: the join doesn't hash every player.
winner_players AS (

    SELECT
        steamid,
        personaname,
        avatar
    FROM {{ ref('steam_player') }}
    WHERE steamid IN winner_authors

)

SELECT
    p.window_name AS window_name,
    p.category,
    p.language,
    toInt32(p.rank) AS rank,
    w.start_date,
    w.end_date,

    -- exception S8: r.* would keep the r. prefix on the USING columns and on nb_votes_up, shared with podium (AL09).
    r.recommendation_id AS recommendation_id,
    r.app_id AS app_id,
    r.review_text,

    r.voted_up,
    r.nb_votes_up AS nb_votes_up,
    r.nb_votes_funny,
    r.weighted_vote_score,

    r.author_steamid,
    -- GetAppReviews no longer sends the author's profile: the review's copy only fills older reviews.
    coalesce(pl.personaname, r.author_personaname) AS author_personaname,
    coalesce(pl.avatar, r.author_avatar) AS author_avatar,
    r.author_playtime_at_review_minutes,
    r.creation_ts

FROM podium AS p
INNER JOIN windows AS w
    USING (window_name)
INNER JOIN winner_reviews AS r
    USING (recommendation_id, app_id)
LEFT JOIN winner_players AS pl
    ON r.author_steamid = pl.steamid
