{{ config(order_by='(window_name, category, language, rank)') }}

-- Anchored on the latest ingested date, like game_window_score.
WITH (SELECT max(review_date) FROM {{ ref('game_review_trend_daily') }}) AS latest,

windows AS (

    SELECT
        'WEEK' AS window_name,
        latest - 6 AS starts_on,
        latest AS ends_on

    UNION ALL

    SELECT
        'MONTH' AS window_name,
        latest - 29 AS starts_on,
        latest AS ends_on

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
        creation_ts >= latest - 29
        AND review_text_length_chars > {{ var('min_review_length', 20) }}
        AND NOT is_generic
        AND language IS NOT NULL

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
        toDate(r.creation_ts) BETWEEN w.starts_on AND w.ends_on
        AND (
            (r.category = 'FUNNY' AND r.nb_votes_funny > 0)
            OR (r.category = 'HELPFUL' AND r.nb_votes_up > 0)
        )

),

-- One review per game, otherwise a heavily reviewed game takes the whole podium.
best_per_game AS (

    SELECT
        window_name,
        category,
        language,
        app_id,
        recommendation_id,
        nb_votes_up,
        primary_score
    FROM candidates
    QUALIFY
        row_number() OVER (
            PARTITION BY window_name, category, language, app_id
            ORDER BY primary_score DESC, nb_votes_up DESC, recommendation_id ASC
        ) = 1

),

ranked AS (

    SELECT
        window_name,
        category,
        language,
        app_id,
        recommendation_id,
        row_number() OVER (
            PARTITION BY window_name, category, language
            ORDER BY primary_score DESC, nb_votes_up DESC, recommendation_id ASC
        ) AS rank
    FROM best_per_game
    QUALIFY rank <= {{ var('top_n_window_reviews', 5) }}

),

winner_keys AS (  -- noqa: ST03

    SELECT
        app_id,
        recommendation_id
    FROM ranked

),

-- IN on the sort key: only the winners' granules are read.
winners AS (

    SELECT
        recommendation_id,
        app_id,
        review_text,
        voted_up,
        nb_votes_up,
        nb_votes_funny,
        weighted_vote_score,
        author_personaname,
        author_avatar,
        author_playtime_at_review_minutes,
        creation_ts
    FROM {{ ref('steam_review') }}
    WHERE
        (app_id, recommendation_id) IN winner_keys

)

SELECT
    k.window_name AS window_name,
    k.category,
    k.language,
    toInt32(k.rank) AS rank,
    w.starts_on,
    w.ends_on,

    r.recommendation_id AS recommendation_id,
    r.app_id AS app_id,
    r.review_text,

    r.voted_up,
    r.nb_votes_up AS votes_up,
    r.nb_votes_funny AS votes_funny,
    r.weighted_vote_score,

    r.author_personaname,
    r.author_avatar,
    r.author_playtime_at_review_minutes,
    r.creation_ts AS created_at

FROM ranked AS k
INNER JOIN windows AS w
    USING (window_name)
INNER JOIN winners AS r
    USING (recommendation_id, app_id)
