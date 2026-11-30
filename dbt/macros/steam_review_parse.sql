{#- `where`: optional filter on the raw columns. -#}
{% macro steam_review_parse(source_relation, where=none) %}
WITH parsed AS (

    SELECT
        recommendation_id,
        app_id,

        -- exception S15: never NULL, but OrNull keeps the Nullable type of the table contract
        toUInt64OrNull(payload.author.steamid::String) AS author_steamid,
        payload.author.personaname::Nullable(String) AS author_personaname,
        payload.author.profile_url::Nullable(String) AS author_profile_url,
        payload.author.avatar::Nullable(String) AS author_avatar,
        payload.author.persona_status::Nullable(String) AS author_persona_status,
        payload.author.num_games_owned::Nullable(Int32) AS author_nb_games_owned,
        payload.author.num_reviews::Nullable(Int32) AS author_nb_reviews,

        payload.author.playtime_forever::Nullable(Int32) AS author_playtime_forever_minutes,
        payload.author.playtime_at_review::Nullable(Int32) AS author_playtime_at_review_minutes,
        payload.author.playtime_last_two_weeks::Nullable(Int32) AS author_playtime_last_two_weeks_minutes,
        toDateTime(payload.author.last_played::Nullable(Int64), 'UTC') AS author_last_play_ts,

        payload.review::Nullable(String) AS review_text,
        toLowCardinality(payload.language::Nullable(String)) AS language,
        payload.voted_up::Nullable(Bool) AS voted_up,
        payload.votes_up::Nullable(Int32) AS nb_votes_up,

        -- Steam sometimes serializes votes_funny as uint32: -1 becomes 4294967295.
        toInt32(
            payload.votes_funny::Nullable(Int64)
            - if(payload.votes_funny::Nullable(Int64) > 2147483647, 4294967296, 0)
        ) AS nb_votes_funny,
        -- exception S15: same as author_steamid
        toDecimal128OrNull(payload.weighted_vote_score::String, 20) AS weighted_vote_score,
        payload.comment_count::Nullable(Int32) AS nb_comments,
        payload.steam_purchase::Nullable(Bool) AS steam_purchase,
        payload.received_for_free::Nullable(Bool) AS received_for_free,
        payload.written_during_early_access::Nullable(Bool) AS written_during_early_access,
        payload.primarily_steam_deck::Nullable(Bool) AS primarily_steam_deck,
        payload.refunded::Nullable(Bool) AS refunded,

        -- In milliseconds, not always whole seconds
        fromUnixTimestamp64Milli(
            toInt64(payload.app_release_date::Nullable(Float64) * 1000), 'UTC'
        ) AS app_release_ts,
        toJSONString(payload.reactions) AS reactions,

        toDateTime(timestamp_created, 'UTC') AS creation_ts,
        toDateTime(timestamp_updated, 'UTC') AS update_ts,
        loaded_at AS load_ts,

        -- The most recent, then the latest capture (loaded_at in the low 32 bits).
        bitShiftLeft(toUInt64(timestamp_updated), 32)
        + toUInt32(toUnixTimestamp(loaded_at)) AS review_version

    FROM {{ source_relation }}
    {%- if where %}
    WHERE {{ where }}
    {%- endif %}

)

SELECT
    *,

    -- Computed here so the text isn't read again downstream.
    toUInt32(lengthUTF8(review_text)) AS review_text_length,
    -- review_text is never NULL: ifNull here and in has_profanity only makes the type Bool, as the contract expects.
    -- Checklist (✅ / ☐) or plain link.
    toBool(ifNull(match(review_text, '[✅☐]|^\\s*(?:https?://|www\\.)\\S+\\s*$'), false)) AS is_generic,
    toBool({{ has_profanity('review_text', 'language') }}) AS has_profanity

FROM parsed
{% endmacro %}
