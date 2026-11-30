{{ config(order_by='(igdb_id, store)') }}

-- A game links several store products (PS4 and PS5 concepts, editions, bundles…).
WITH store_products AS (

    SELECT
        igdb_id,
        'PLAYSTATION' AS store,
        product_id
    FROM {{ ref('igdb_game') }}
    ARRAY JOIN playstation_concept_ids AS product_id

    UNION ALL

    SELECT
        igdb_id,
        'XBOX' AS store,
        product_id
    FROM {{ ref('igdb_game') }}
    ARRAY JOIN xbox_product_ids AS product_id

),

store_ratings AS (

    SELECT
        'PLAYSTATION' AS store,
        concept_id AS product_id,
        average_rating,
        rating_count,
        platforms
    FROM {{ source('raw', 'playstation_store_ratings') }}

    UNION ALL

    SELECT
        'XBOX' AS store,
        product_id,
        average_rating,
        rating_count,
        platforms
    FROM {{ source('raw', 'xbox_store_ratings') }}

)

-- Average weighted by rating count; the product id breaks ties on the most-rated product.
SELECT
    p.igdb_id AS igdb_id,
    p.store AS store,
    round(sum(r.average_rating * r.rating_count) / sum(r.rating_count), 2) AS avg_rating,
    sum(r.rating_count) AS nb_ratings,
    arraySort(groupUniqArrayArray(r.platforms)) AS platforms,
    argMax(p.product_id, (r.rating_count, p.product_id)) AS product_id
FROM store_products AS p
INNER JOIN store_ratings AS r
    ON p.store = r.store AND p.product_id = r.product_id
GROUP BY ALL
