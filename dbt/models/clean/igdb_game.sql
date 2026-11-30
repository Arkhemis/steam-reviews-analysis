{{ config(order_by='igdb_id') }}

-- An IGDB game can link several Steam editions: we keep the most reviewed one.
SELECT
    i.* EXCEPT (name, game_type, game_status, loaded_at),
    i.name AS game_name,
    replaceRegexpAll(upper(i.game_type), '[^A-Z0-9]+', '_') AS game_type,
    replaceRegexpAll(upper(i.game_status), '[^A-Z0-9]+', '_') AS game_status

FROM {{ source('raw', 'igdb_games') }} AS i
LEFT JOIN {{ source('raw', 'steam_review_counts') }} AS c
    ON i.steam_app_id = c.app_id
-- An edition not counted yet ranks last
ORDER BY i.igdb_id ASC, ifNull(c.total_reviews, 0) DESC, i.steam_app_id ASC
LIMIT 1 BY i.igdb_id
