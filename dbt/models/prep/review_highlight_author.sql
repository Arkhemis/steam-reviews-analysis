-- No review text here: the join to steam_player sorts every pick by steamid.
{{ config(
    order_by='(app_id, recommendation_id)',
    query_settings={'join_algorithm': 'full_sorting_merge', 'max_bytes_before_external_sort': 268435456},
) }}

SELECT
    p.recommendation_id AS recommendation_id,
    p.app_id AS app_id,
    p.update_ts AS update_ts,
    p.author_steamid AS author_steamid,
    p.rank_in_game AS rank_in_game,
    p.pick AS pick,

    pl.personaname,
    pl.profile_url,
    pl.avatar

FROM {{ ref('review_highlight_pick') }} AS p
LEFT JOIN {{ ref('steam_player') }} AS pl
    ON p.author_steamid = pl.steamid
