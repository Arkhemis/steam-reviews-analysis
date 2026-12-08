{{ config(order_by=('language', 'app_id')) }}

WITH description AS (

    SELECT
        app_id,
        language,
        description,
        -- Same tokens as the game and its word embeddings: runs of letters and digits
        length(extractAll(description, '[\\p{L}\\p{N}]+')) AS nb_words
    FROM {{ ref('game_description') }}

)

SELECT
    d.app_id AS app_id,
    d.language AS language,
    g.game_name AS game_name,
    d.description AS description,
    d.nb_words AS nb_words,
    r.nb_reviews AS nb_reviews
FROM description AS d
LEFT JOIN {{ ref('game_detail') }} AS g
    ON d.app_id = g.steam_app_id
LEFT JOIN {{ ref('game_review_count') }} AS r
    ON d.app_id = r.steam_app_id
-- Known enough to be guessed, long enough to play, short enough to finish.
WHERE
    g.app_type = 'GAME'
    AND g.is_available
    AND g.game_name IS NOT NULL
    AND NOT r.is_delisted
    AND r.nb_reviews >= 10000
    AND d.nb_words BETWEEN 60 AND 450
