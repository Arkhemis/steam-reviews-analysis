{{ config(order_by='(app_id, start_date)') }}

WITH eligible_events AS (

    SELECT
        app_id,
        gid,
        start_date,
        event_category,
        headline,
        nb_votes_up,
        nb_votes_down,
        nb_comments,
        image_urls,
        nb_votes_up + nb_votes_down AS nb_votes,

        -- No vote: no negative share
        coalesce(
            nb_votes_down / nullIf(nb_votes_up + nb_votes_down, 0),
            0
        ) AS pct_negative_votes

    FROM {{ ref('steam_event_categorized') }}
    WHERE event_category IN ('NEWS', 'UPDATE')

),

monthly_score AS (

    SELECT
        app_id,
        toStartOfMonth(review_date) AS review_month,
        sum(nb_reviews) AS reviews,
        sum(nb_positive_reviews) AS positive_reviews
    FROM {{ ref('game_review_trend_daily') }}
    GROUP BY ALL

),

monthly_baseline AS (

    SELECT
        app_id,
        review_month,
        reviews,
        positive_reviews / reviews AS pct_positive_reviews,

        -- First month: empty window, NULL baseline.
        sum(positive_reviews) OVER w
        / nullIf(sum(reviews) OVER w, 0) AS baseline_positive

    FROM monthly_score
    WINDOW w AS (
        PARTITION BY app_id
        ORDER BY review_month
        ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
    )

),

shock_months AS (

    SELECT
        app_id,
        review_month,
        pct_positive_reviews - baseline_positive AS delta
    FROM monthly_baseline
    WHERE
        reviews >= {{ var('shock_min_reviews', 200) }}
        AND abs(pct_positive_reviews - baseline_positive) >= {{ var('shock_delta', 0.15) }}

),

-- The game's milestones: the announcements that drew the most reaction in the year.
most_discussed AS (

    SELECT
        app_id,
        gid
    FROM eligible_events
    QUALIFY
        row_number() OVER (
            PARTITION BY app_id, toYear(start_date)
            ORDER BY nb_votes DESC, nb_comments DESC, gid ASC
        ) <= {{ var('top_n_events_per_year', 3) }}

),

controversial AS (

    SELECT
        app_id,
        gid
    FROM eligible_events
    WHERE
        pct_negative_votes > {{ var('controversy_pct_negative', 0.25) }}
        AND nb_votes >= {{ var('controversy_min_votes', 100) }}
    QUALIFY
        row_number() OVER (
            PARTITION BY app_id, toStartOfMonth(start_date)
            ORDER BY nb_votes_down DESC, gid ASC
        ) <= {{ var('top_n_controversial_per_month', 1) }}

),

-- For each outlier month, the announcement whose reception goes the same way.
shock_rescue AS (

    SELECT
        e.app_id AS app_id,
        e.gid AS gid
    FROM eligible_events AS e
    INNER JOIN shock_months AS s
        ON
            e.app_id = s.app_id
            AND toStartOfMonth(e.start_date) = s.review_month
    WHERE e.nb_votes >= {{ var('controversy_min_votes', 100) }}
    QUALIFY
        row_number() OVER (
            PARTITION BY e.app_id, toStartOfMonth(e.start_date)
            -- A month that dropped picks the most rejected announcement, a month that rose the best received
            ORDER BY
                CASE WHEN s.delta < 0 THEN e.pct_negative_votes ELSE -e.pct_negative_votes END DESC,
                e.nb_votes DESC,
                e.gid ASC
        ) = 1

),

selected AS (

    SELECT
        app_id,
        gid
    FROM most_discussed

    UNION DISTINCT

    SELECT
        app_id,
        gid
    FROM controversial

    UNION DISTINCT

    SELECT
        app_id,
        gid
    FROM shock_rescue

)

SELECT
    e.* EXCEPT (image_urls, nb_votes, pct_negative_votes),
    round(e.pct_negative_votes, 4) AS pct_negative_votes,

    row_number() OVER (
        PARTITION BY e.app_id, toYear(e.start_date)
        ORDER BY e.nb_votes DESC, e.nb_comments DESC, e.gid ASC
    ) AS rank_in_year,

    -- An empty array returns ''.
    if(empty(e.image_urls), NULL, e.image_urls[1]) AS image_url,

    CAST(
        e.pct_negative_votes <= {{ var('controversy_pct_negative', 0.25) }}
        OR e.nb_votes < {{ var('controversy_min_votes', 100) }},
        'Nullable(Bool)'
    ) AS is_well_received

FROM eligible_events AS e
INNER JOIN selected
    USING (app_id, gid)
