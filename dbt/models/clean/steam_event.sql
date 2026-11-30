{{ config(order_by='(app_id, gid)') }}

SELECT
    app_id,
    gid,

    -- announcement_body.gid is the post id, distinct from the event gid
    JSONExtract(payload, 'announcement_body', 'gid', 'Nullable(String)') AS announcement_gid,

    -- Grouped into families in steam_event_categorized
    JSONExtract(payload, 'event_type', 'Nullable(Int32)') AS event_type,
    JSONExtract(payload, 'comment_type', 'Nullable(String)') AS comment_type,

    -- 0 and '' when the event ships no build
    nullIf(JSONExtract(payload, 'build_id', 'Nullable(Int64)'), 0) AS build_id,
    nullIf(JSONExtract(payload, 'build_branch', 'Nullable(String)'), '') AS build_branch,

    JSONExtract(payload, 'announcement_body', 'headline', 'Nullable(String)') AS headline,
    -- Some announcements have an empty body
    nullIf(JSONExtractString(payload, 'announcement_body', 'body'), '') AS announcement_text,
    JSONExtract(payload, 'announcement_body', 'tags', 'Array(String)') AS tags,

    -- CP02: sqlfluff doesn't take Steam's rtime32_start_time as snake case.
    toDateTime(rtime32_start_time, 'UTC') AS start_ts,  -- noqa: CP02
    toDateTime(JSONExtract(payload, 'announcement_body', 'posttime', 'Nullable(Int64)'), 'UTC') AS post_ts,
    toDateTime(JSONExtract(payload, 'announcement_body', 'updatetime', 'Nullable(Int64)'), 'UTC') AS update_ts,
    toDateTime(JSONExtract(payload, 'rtime32_last_modified', 'Nullable(Int64)'), 'UTC') AS last_modification_ts,

    -- Steam uses 0 for "absent".
    toDateTime(nullIf(JSONExtract(payload, 'rtime32_end_time', 'Nullable(Int64)'), 0), 'UTC') AS end_ts,
    toDateTime(nullIf(JSONExtract(payload, 'rtime32_visibility_start', 'Nullable(Int64)'), 0), 'UTC')
        AS visibility_start_ts,
    toDateTime(nullIf(JSONExtract(payload, 'rtime32_visibility_end', 'Nullable(Int64)'), 0), 'UTC')
        AS visibility_end_ts,
    toDateTime(nullIf(JSONExtract(payload, 'rtime_created', 'Nullable(Int64)'), 0), 'UTC') AS creation_ts,
    toDateTime(nullIf(JSONExtract(payload, 'rtime_mod_reviewed', 'Nullable(Int64)'), 0), 'UTC')
        AS moderation_review_ts,

    JSONExtract(payload, 'announcement_body', 'voteupcount', 'Nullable(Int32)') AS nb_votes_up,
    JSONExtract(payload, 'announcement_body', 'votedowncount', 'Nullable(Int32)') AS nb_votes_down,
    JSONExtract(payload, 'announcement_body', 'commentcount', 'Nullable(Int32)') AS nb_comments,

    loaded_at AS load_ts

FROM {{ source('raw', 'steam_events') }}
