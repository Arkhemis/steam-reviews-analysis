{{ config(order_by='(app_id, gid)') }}

SELECT

    e.steam_app_id AS app_id,
    e.gid,
    toDate(e.start_ts) AS started_on,
    CASE
        WHEN e.event_type IN (28, 1) THEN 'NEWS'
        WHEN e.event_type IN (12, 13, 14) THEN 'UPDATE'
        WHEN e.event_type IN (20, 21, 35, 31) THEN 'PROMOTION'
        WHEN e.event_type IN (22, 23, 24, 30, 32) THEN 'IN_GAME_EVENT'
        WHEN e.event_type IN (9, 11, 18, 19) THEN 'STREAM'
        WHEN e.event_type = 34 THEN 'CROSS_PROMO'
        WHEN e.event_type IN (10, 15, 16) THEN 'RELEASE'
        WHEN e.event_type IN (17, 25, 26) THEN 'CONTEST'
        WHEN e.event_type = 29 THEN 'BETA'
        WHEN e.event_type = 27 THEN 'EXPO'
        ELSE 'OTHER'
    END AS event_category,
    e.headline,
    e.announcement_text,
    e.nb_votes_up AS votes_up,
    e.nb_votes_down AS votes_down,
    e.nb_comments AS comment_count,

    -- Steam replaces {STEAM_CLAN_IMAGE} with the root of its groups' CDN.
    arrayMap(
        img -> replaceAll(img[1], '{STEAM_CLAN_IMAGE}', 'https://clan.cloudflare.steamstatic.com/images'),  -- noqa: RF03
        extractAllGroups(ifNull(e.announcement_text, ''), '\\[img\\]([^\\[]+?)\\[/img\\]')
    ) AS image_urls

FROM {{ ref('steam_event') }} AS e
