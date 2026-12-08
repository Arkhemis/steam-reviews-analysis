# /// script
# requires-python = ">=3.12"
# dependencies = ["simplemma==2.0.0"]
# ///
"""Write the lemmas of an embeddings vocabulary, for the guessing game.

Run after train_embeddings.py, on the same directory:

    uv run scripts/build_lemmas.py french --out-dir ~/steam-embeddings

Reads `<language>.words.txt` and writes `<language>.lemmas.tsv`: one word per
line followed by its lemmas, comma-separated (`est\têtre`, `des\tde,du`), only
for words whose lemma differs from the word. In the game, guessing a lemma
reveals every word it lemmatizes (`être` reveals `est` and `sont`), and not the
other way round.
"""

import argparse
from pathlib import Path

import simplemma

LANGUAGE_CODES = {"english": "en", "french": "fr"}

# Elided and contracted articles that simplemma keeps as they are.
OVERRIDES = {
    "french": {
        "l": ["le"],
        "d": ["de"],
        "du": ["de"],
        "des": ["de", "du"],
        "j": ["je"],
        "m": ["me"],
        "t": ["te"],
        "s": ["se"],
        "c": ["ce"],
        "n": ["ne"],
        "qu": ["que"],
    },
    "english": {},
}


def lemmas_of(word: str, language: str) -> list[str]:
    if word in OVERRIDES[language]:
        return OVERRIDES[language][word]
    lemma = simplemma.lemmatize(word, lang=LANGUAGE_CODES[language]).lower()
    return [lemma] if lemma != word else []


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("language", choices=sorted(LANGUAGE_CODES))
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    out_dir = args.out_dir.expanduser()
    words = (out_dir / f"{args.language}.words.txt").read_text().split()
    lines = [
        f"{word}\t{','.join(lemmas)}"
        for word in words
        if (lemmas := lemmas_of(word, args.language))
    ]
    (out_dir / f"{args.language}.lemmas.tsv").write_text("\n".join(lines) + "\n")
    print(f"Wrote {len(lines)} lemmatized words out of {len(words)}")


if __name__ == "__main__":
    main()
