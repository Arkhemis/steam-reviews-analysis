{{ config(order_by='steam_app_id') }}

WITH details AS (
    SELECT
        app_id,
        payload,
        JSONExtract(payload, 'type', 'Nullable(Int64)') AS type
    FROM {{ source('raw', 'steam_game_details') }}
)

SELECT
    app_id AS steam_app_id,
    -- Steam sends an empty name for some apps
    nullIf(JSONExtractString(payload, 'name'), '') AS game_name,

    multiIf(
        type = 0, 'GAME',
        type = 1, 'DEMO',
        type = 2, 'MOD',
        type = 4, 'DLC',
        type = 11, 'MUSIC',
        'OTHER'
    ) AS app_type,
    JSONExtract(payload, 'related_items', 'parent_appid', 'Nullable(UInt32)') AS parent_steam_app_id,

    -- success = 15: app removed from the store, empty details
    CAST(JSONExtract(payload, 'success', 'Nullable(Int64)') = 1, 'Nullable(Bool)') AS is_available,
    JSONExtract(payload, 'visible', 'Nullable(Bool)') AS is_visible,
    -- Steam only sends these four keys when they are true
    ifNull(JSONExtract(payload, 'unlisted', 'Nullable(Bool)'), false) AS is_unlisted,
    ifNull(JSONExtract(payload, 'is_free', 'Nullable(Bool)'), false) AS is_free,
    ifNull(JSONExtract(payload, 'is_early_access', 'Nullable(Bool)'), false) AS is_early_access,
    ifNull(JSONExtract(payload, 'is_coming_soon', 'Nullable(Bool)'), false) AS is_coming_soon,

    -- original_price_in_cents is missing for over half the apps: fall back to the final price
    toDecimal64(
        coalesce(
            JSONExtract(payload, 'best_purchase_option', 'original_price_in_cents', 'Nullable(Int64)'),
            JSONExtract(payload, 'best_purchase_option', 'final_price_in_cents', 'Nullable(Int64)')
        ),
        2
    ) / 100 AS price_usd,

    -- Planned rather than actual date when is_coming_soon; Steam uses 0 for "absent"
    toDate(nullIf(JSONExtract(payload, 'release', 'steam_release_date', 'Nullable(Int64)'), 0), 'UTC')
        AS steam_release_date,
    toDate(nullIf(JSONExtract(payload, 'release', 'original_release_date', 'Nullable(Int64)'), 0), 'UTC')
        AS original_release_date,
    toDate(
        nullIf(JSONExtract(payload, 'release', 'release_from_early_access_date', 'Nullable(Int64)'), 0), 'UTC'
    ) AS release_from_early_access_date,

    arrayMap(c -> JSONExtractString(c, 'name'), JSONExtractArrayRaw(payload, 'basic_info', 'developers'))
        AS steam_developers,
    arrayMap(c -> JSONExtractString(c, 'name'), JSONExtractArrayRaw(payload, 'basic_info', 'publishers'))
        AS steam_publishers

FROM details
