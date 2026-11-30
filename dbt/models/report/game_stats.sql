{{ config(order_by='steam_app_id') }}

-- AL09: the USING columns, and game_name shared with game_detail, would keep their i. prefix.
SELECT
    i.igdb_id AS igdb_id,
    i.steam_app_id AS steam_app_id,
    i.game_name AS game_name,
    i.* EXCEPT (igdb_id, steam_app_id, game_name, playstation_concept_ids, xbox_product_ids),

    g.parent_steam_app_id,
    g.price_usd,
    g.app_type,
    g.steam_developers,
    g.steam_publishers,
    g.is_free,
    g.is_early_access,
    g.is_coming_soon,
    g.is_available,
    -- No row in game_review_count yet: not delisted
    ifNull(grc.is_delisted, false) AS is_delisted,

    grc.nb_reviews,
    -- Steam lists some games without any review
    round(grc.nb_positive_reviews / nullIf(grc.nb_reviews, 0), 4) AS pct_positive_reviews,
    grc.review_score,

    review_agg.median_playtime_forever_minutes,
    round(review_agg.pct_steam_deck_reviews, 4) AS pct_steam_deck_reviews,
    round(review_agg.pct_refunded_reviews, 4) AS pct_refunded_reviews,

    psn.avg_rating AS avg_playstation_rating,
    psn.nb_ratings AS nb_playstation_ratings,
    psn.platforms AS playstation_platforms,
    psn.product_id AS playstation_concept_id,
    xbox.avg_rating AS avg_xbox_rating,
    xbox.nb_ratings AS nb_xbox_ratings,
    xbox.platforms AS xbox_platforms,
    xbox.product_id AS xbox_product_id

FROM {{ ref('igdb_game') }} AS i
LEFT JOIN {{ ref('game_review_count') }} AS grc
    USING (steam_app_id)
LEFT JOIN {{ ref('steam_review_agg') }} AS review_agg
    USING (steam_app_id)
LEFT JOIN {{ ref('game_detail') }} AS g
    USING (steam_app_id)
LEFT JOIN {{ ref('console_game_rating') }} AS psn
    ON i.igdb_id = psn.igdb_id AND psn.store = 'PLAYSTATION'
LEFT JOIN {{ ref('console_game_rating') }} AS xbox
    ON i.igdb_id = xbox.igdb_id AND xbox.store = 'XBOX'
