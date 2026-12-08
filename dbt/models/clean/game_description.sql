{{ config(order_by='(app_id, language)') }}

WITH descriptions AS (
    SELECT
        app_id,
        language,
        description_bbcode
    FROM {{ source('raw', 'steam_game_descriptions') }}
    WHERE description_bbcode IS NOT NULL
),

english_descriptions AS (
    SELECT
        app_id,
        description_bbcode AS english_bbcode
    FROM descriptions
    WHERE language = 'english'
)

SELECT
    d.app_id AS app_id,
    d.language AS language,
    -- BBCode to plain text, one paragraph per line:
    -- 1. images and videos dropped with their content (a URL, never nested text);
    -- 2. block tags (paragraphs, headings, list items, quotes, tables) become line breaks;
    -- 3. inline tags (bold, links, spoilers…) dropped, their text kept;
    -- 4. Steam's escaped brackets (\[) turned back into brackets;
    -- 5. spaces and tabs collapsed, blank lines removed.
    -- A closed, case-insensitive tag list: bracketed words such as "[Story]"
    -- are part of the text. A known tag is dropped even when escaped:
    -- translators type "\[b]" by hand.
    nullIf(
        trim(
            BOTH ' \n' FROM
            replaceRegexpAll(
                replaceRegexpAll(
                    replaceRegexpAll(
                        replaceRegexpAll(
                            replaceRegexpAll(
                                replaceRegexpAll(
                                    d.description_bbcode,
                                    '(?i)\\[(img|video|previewyoutube)\\b[^\\]]*\\][^\\[]*\\[/(img|video|previewyoutube)\\]',
                                    ''
                                ),
                                '(?i)\\\\?\\[/?(p|h[1-6]|list|olist|\\*|hr|quote|table|tr|th|td|code)([ =][^\\]]*)?\\]',
                                '\n'
                            ),
                            '(?i)\\\\?\\[/?(b|i|u|s|strike|url|spoiler|noparse|expand|carousel)([ =][^\\]]*)?\\]',
                            ''
                        ),
                        '\\\\([\\[\\]])',
                        '\\1'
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
LEFT JOIN english_descriptions AS e ON d.app_id = e.app_id
-- Steam answers in English when a game has no translation: such a row is not
-- a description in that language. Kept while the English text is not fetched yet.
WHERE
    d.language = 'english'
    OR e.english_bbcode IS NULL
    OR d.description_bbcode != e.english_bbcode
