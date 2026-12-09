-- No review text here: the join to steam_player sorts every pick by author_steamid.
{{ config(
    order_by='(app_id, recommendation_id)',
    query_settings={'join_algorithm': 'full_sorting_merge', 'max_bytes_before_external_sort': 268435456},
) }}

SELECT
    p.*,
    pl.personaname,
    pl.profile_url,
    pl.avatar

FROM {{ ref('review_highlight_pick') }} AS p
LEFT JOIN {{ ref('steam_player') }} AS pl
    ON p.author_steamid = pl.user_id
