{{ config(order_by='steamid') }}

SELECT
    steamid,
    JSONExtractString(payload, 'personaname') AS personaname,
    JSONExtractString(payload, 'profileurl') AS profile_url,
    -- Hash, like author_avatar in steam_review: the website builds the URL.
    JSONExtractString(payload, 'avatarhash') AS avatar,
    -- Only set by the player, and only visible on public profiles.
    JSONExtract(payload, 'loccountrycode', 'Nullable(String)') AS country_code,
    toDateTime(JSONExtract(payload, 'timecreated', 'Nullable(Int64)'), 'UTC') AS creation_ts,
    toBool(JSONExtractInt(payload, 'communityvisibilitystate') = 3) AS is_public_profile

FROM {{ source('raw', 'steam_player_summaries') }}
WHERE payload IS NOT NULL
