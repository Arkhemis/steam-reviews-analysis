-- ReplacingMergeTree only deduplicates on merge: read with final = 1.
CREATE DATABASE IF NOT EXISTS raw;

-- ---------------------------------------------------------------------------
-- Game list (IGDB source), one row per Steam edition
-- ---------------------------------------------------------------------------
-- parent_companies: top-level group of the developers and publishers.
CREATE TABLE IF NOT EXISTS raw.igdb_games (
    igdb_id              UInt64,
    steam_app_id         UInt32,
    name                 Nullable(String),
    alternative_names    Array(String),
    first_release_date   Nullable(Date32),
    game_type            LowCardinality(Nullable(String)),
    game_status          LowCardinality(Nullable(String)),
    genres               Array(String),
    themes               Array(String),
    game_modes           Array(String),
    player_perspectives  Array(String),
    game_engines         Array(String),
    developers           Array(String),
    publishers           Array(String),
    porting_companies    Array(String),
    supporting_companies Array(String),
    developer_countries  Array(String),
    parent_companies     Array(String),
    cover_url            Nullable(String),
    loaded_at            DateTime64(6, 'UTC') DEFAULT now64(6),
    playstation_concept_ids Array(String),
    xbox_product_ids     Array(String)
) ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (igdb_id, steam_app_id);

-- ---------------------------------------------------------------------------
-- Player ratings on console stores, out of 5 stars
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw.playstation_store_ratings (
    concept_id     String,
    average_rating Float64,
    rating_count   UInt64,
    platforms      Array(String),
    loaded_at      DateTime64(6, 'UTC') DEFAULT now64(6)
) ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY concept_id;

CREATE TABLE IF NOT EXISTS raw.xbox_store_ratings (
    product_id     String,
    average_rating Float64,
    rating_count   UInt64,
    platforms      Array(String),
    loaded_at      DateTime64(6, 'UTC') DEFAULT now64(6)
) ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY product_id;

-- ---------------------------------------------------------------------------
-- Census: reviews count per game
-- ---------------------------------------------------------------------------
-- latest_timestamp_updated: most recently modified review at the last probe.
-- is_delisted: page removed from the store, no longer served by GetAppReviews.
CREATE TABLE IF NOT EXISTS raw.steam_review_counts (
    app_id                      UInt32,
    total_reviews               Nullable(Int64),
    total_positive              Nullable(Int64),
    total_negative              Nullable(Int64),
    review_score                Nullable(Int32),
    review_score_desc           Nullable(String),
    checked_at                  DateTime64(6, 'UTC') DEFAULT now64(6),
    prev_total_reviews          Nullable(Int64),
    last_backfill_at            Nullable(DateTime64(6, 'UTC')),
    last_seen_timestamp_updated Nullable(Int64),
    total_reviews_backfilled    Nullable(Int64),
    latest_timestamp_updated    Nullable(Int64),
    is_delisted                 Bool DEFAULT false
) ENGINE = MergeTree
ORDER BY app_id
SETTINGS enable_block_number_column = 1, enable_block_offset_column = 1;

-- ---------------------------------------------------------------------------
-- Reviews, all versions
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw.steam_reviews (
    recommendation_id UInt64,
    app_id            UInt32,
    -- ZSTD(3): ratio 3.2 versus 1.9 with the default LZ4.
    payload           JSON CODEC(ZSTD(3)),
    timestamp_created Int64 CODEC(Delta, ZSTD),
    timestamp_updated Int64 CODEC(Delta, ZSTD),
    loaded_at         DateTime64(6, 'UTC') DEFAULT now64(6) CODEC(Delta, ZSTD)
) ENGINE = ReplacingMergeTree(loaded_at)
PARTITION BY toYYYYMM(loaded_at)
ORDER BY (app_id, recommendation_id, timestamp_updated);

-- ---------------------------------------------------------------------------
-- Steam announcements per game (patch notes, updates, news)
-- ---------------------------------------------------------------------------
-- payload as String: announcement bodies dominate, JSON would gain nothing.
CREATE TABLE IF NOT EXISTS raw.steam_events (
    gid                String,
    app_id             UInt32,
    payload            String CODEC(ZSTD(3)),
    payload_hash       UInt64,
    rtime32_start_time Nullable(Int64),
    loaded_at          DateTime64(6, 'UTC') DEFAULT now64(6)
) ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (app_id, gid);

-- ---------------------------------------------------------------------------
-- Steam store pages per game (type, parent DLC, early access, dates)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw.steam_game_details (
    app_id    UInt32,
    payload   String CODEC(ZSTD(3)),
    loaded_at DateTime64(6, 'UTC') DEFAULT now64(6)
) ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY app_id;

-- ---------------------------------------------------------------------------
-- "About This Game" text per game and language (GetItems, BBCode)
-- ---------------------------------------------------------------------------
-- description_bbcode NULL: page without a description.
CREATE TABLE IF NOT EXISTS raw.steam_game_descriptions (
    app_id             UInt32,
    language           LowCardinality(String),
    description_bbcode Nullable(String) CODEC(ZSTD(3)),
    loaded_at          DateTime64(6, 'UTC') DEFAULT now64(6)
) ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY (app_id, language);

-- ---------------------------------------------------------------------------
-- Steam profiles of review authors (GetPlayerSummaries)
-- ---------------------------------------------------------------------------
-- payload NULL: account missing from the response (deleted).
CREATE TABLE IF NOT EXISTS raw.steam_player_summaries (
    steamid   UInt64,
    payload   Nullable(String) CODEC(ZSTD(3)),
    loaded_at DateTime64(6, 'UTC') DEFAULT now64(6)
) ENGINE = ReplacingMergeTree(loaded_at)
ORDER BY steamid;

-- ---------------------------------------------------------------------------
-- LLM summaries of reviews per game
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw.game_review_summaries (
    app_id                      UInt32,
    summary                     String,
    pros                        Array(String),
    cons                        Array(String),
    model                       String,
    reviews_used                Int32,
    total_reviews_at_generation Int64,
    generated_at                DateTime64(6, 'UTC')
) ENGINE = ReplacingMergeTree(generated_at)
ORDER BY app_id;
