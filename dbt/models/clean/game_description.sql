{{ config(order_by='(steam_app_id, language)') }}

WITH descriptions AS (
    SELECT
        app_id AS steam_app_id,
        language,
        description_bbcode
    FROM {{ source('raw', 'steam_game_descriptions') }}
    WHERE description_bbcode IS NOT NULL
),

english_descriptions AS (
    SELECT
        steam_app_id,
        description_bbcode AS english_bbcode
    FROM descriptions
    WHERE language = 'english'
)

SELECT
    d.steam_app_id AS steam_app_id,
    d.language AS language,
    -- BBCode to plain text, one paragraph per line:
    -- 1. images and videos dropped with their content;
    -- 2. block tags (paragraphs, headings, list items, quotes, tables) become line breaks;
    -- 3. inline tags (bold, links, spoilers…) dropped, their text kept;
    -- 4. spaces and tabs collapsed, blank lines removed.
    -- A closed tag list: Steam writes them in lowercase, and bracketed words
    -- such as "[Story]" are part of the text.
    nullIf(
        trim(
            BOTH ' \n' FROM
            replaceRegexpAll(
                replaceRegexpAll(
                    replaceRegexpAll(
                        replaceRegexpAll(
                            replaceRegexpAll(
                                d.description_bbcode,
                                '(?s)\\[(img|video|previewyoutube)\\b[^\\]]*\\].*?\\[/(img|video|previewyoutube)\\]',
                                ''
                            ),
                            '\\[/?(p|h[1-6]|list|olist|\\*|hr|quote|table|tr|th|td|code)([ =][^\\]]*)?\\]',
                            '\n'
                        ),
                        '\\[/?(b|i|u|s|strike|url|spoiler|noparse|expand|carousel)([ =][^\\]]*)?\\]',
                        ''
                    ),
                    '[ \\t\\r]+',
                    ' '
                ),
                '\\s*\\n\\s*',
                '\n'
            )
        ),
        ''
    ) AS description

FROM descriptions AS d
LEFT JOIN english_descriptions AS e ON d.steam_app_id = e.steam_app_id
-- Steam answers in English when a game has no translation: such a row is not
-- a description in that language. Kept while the English text is not fetched yet.
WHERE
    d.language = 'english'
    OR e.english_bbcode IS NULL
    OR d.description_bbcode != e.english_bbcode
