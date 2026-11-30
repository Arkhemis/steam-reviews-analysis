{{ config(order_by='(app_id, gid)') }}

SELECT
    e.app_id,
    e.gid,
    toDate(e.start_ts) AS start_date,
    multiIf(
        e.event_type IN (28, 1), 'NEWS',
        e.event_type IN (12, 13, 14), 'UPDATE',
        e.event_type IN (20, 21, 35, 31), 'PROMOTION',
        e.event_type IN (22, 23, 24, 30, 32), 'IN_GAME_EVENT',
        e.event_type IN (9, 11, 18, 19), 'STREAM',
        e.event_type = 34, 'CROSS_PROMO',
        e.event_type IN (10, 15, 16), 'RELEASE',
        e.event_type IN (17, 25, 26), 'CONTEST',
        e.event_type = 29, 'BETA',
        e.event_type = 27, 'EXPO',
        'OTHER'
    ) AS event_category,
    e.headline,
    e.announcement_text,
    e.nb_votes_up,
    e.nb_votes_down,
    e.nb_comments,

    -- The [img] tags of the BBCode body; Steam replaces {STEAM_CLAN_IMAGE} with the root of its groups' CDN.
    -- RF03: the lambda's own variable can't be qualified.
    arrayMap(
        img -> replaceAll(img[1], '{STEAM_CLAN_IMAGE}', 'https://clan.cloudflare.steamstatic.com/images'),  -- noqa: RF03
        -- extractAllGroups doesn't take a Nullable: an empty body has no image
        extractAllGroups(ifNull(e.announcement_text, ''), '\\[img\\]([^\\[]+?)\\[/img\\]')
    ) AS image_urls

FROM {{ ref('steam_event') }} AS e
