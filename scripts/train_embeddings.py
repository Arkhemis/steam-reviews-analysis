# /// script
# requires-python = "==3.12.*"
# dependencies = ["fasttext-wheel==0.9.2", "numpy<2"]
# ///
"""Train the word embeddings of the description guessing game, one language at a time.

Run by hand on a workstation, not by Dagster:

    uv run scripts/train_embeddings.py french --out-dir ~/steam-embeddings

1. Export: streams Steam reviews and game descriptions from the prod ClickHouse,
   over SSH, into `<out-dir>/<language>.corpus.txt`, one text per line. An
   existing corpus file is reused; delete it to export again.
2. Train: fastText skipgram on that corpus, saved as `<language>.bin`.
3. Reduce: keeps the most frequent words and writes what the website loads:
   - `<language>.words.txt`: one word per line, most frequent first;
   - `<language>.vectors.f16`: one row per word, same order, `dim` float16
     values per row, little-endian, L2-normalised so a dot product is a cosine,
     after removing the directions all words share (see
     `remove_common_directions`);
   - `<language>.meta.json`: word count, dimension and training parameters.

Tokens are lowercase runs of Unicode letters and digits: "L'arme" gives "l" and
"arme", "rogue-like" gives "rogue" and "like". The game must split its text the
same way, or its words will miss the vocabulary.
"""

import argparse
import json
import os
import subprocess
from pathlib import Path

import fasttext
import numpy as np

CLICKHOUSE_CONTAINER = "steam-reviews-analysis-clickhouse-1"
TOKENIZE = (
    r"arrayStringConcat(extractAll(lowerUTF8({column}), '[\\p{{L}}\\p{{N}}]+'), ' ')"
)


def export_query(language: str, review_sample_pct: int) -> str:
    """Corpus query: sampled non-generic reviews, then the cleaned descriptions."""
    review_text = TOKENIZE.format(column="review_text")
    description = TOKENIZE.format(column="description")
    return f"""
SELECT {review_text}
FROM clean.steam_review
WHERE language = '{language}'
  AND NOT is_generic
  AND review_text_length >= 20
  AND cityHash64(recommendation_id) % 100 < {review_sample_pct}
UNION ALL
SELECT {description}
FROM clean.game_description
WHERE language = '{language}'
SETTINGS max_threads = 2
FORMAT TSVRaw
"""


def export_corpus(ssh_host: str, query: str, corpus_path: Path) -> None:
    """Stream the query result into the corpus file, through a temporary file."""
    partial_path = corpus_path.with_suffix(".partial")
    remote = f"docker exec -i {CLICKHOUSE_CONTAINER} clickhouse-client"
    with partial_path.open("wb") as out:
        subprocess.run(
            ["ssh", "-C", ssh_host, remote],
            input=query.encode(),
            stdout=out,
            check=True,
        )
    partial_path.rename(corpus_path)


def remove_common_directions(vectors: np.ndarray, nb_components: int = 2) -> np.ndarray:
    """Subtract the mean vector and the top principal components ("all-but-the-top").

    Raw fastText vectors share a common direction that inflates every cosine,
    most of all for frequent words: "de" scored above 0.35 against half the
    words of a description. Without it, function words light up about as
    rarely as on Pédantix (4 to 7 % of a page) and content words keep their
    neighbours. The components are estimated on the 50,000 most frequent words.
    """
    centered = vectors - vectors.mean(axis=0)
    _, _, components = np.linalg.svd(centered[:50_000], full_matrices=False)
    top = components[:nb_components]
    return centered - (centered @ top.T) @ top


def reduce_vocabulary(
    words: list[str], counts: list[int], vectors: np.ndarray, max_words: int
) -> tuple[list[str], np.ndarray]:
    """Keep the `max_words` most frequent tokens holding a letter, L2-normalised.

    Dropping tokens with other characters removes fastText's `</s>` marker.
    """
    order = sorted(range(len(words)), key=lambda i: -counts[i])
    kept = [i for i in order if words[i].isalnum() and not words[i].isdigit()][
        :max_words
    ]
    kept_vectors = remove_common_directions(vectors[kept].astype(np.float32))
    norms = np.linalg.norm(kept_vectors, axis=1, keepdims=True)
    kept_vectors /= np.where(norms == 0, 1, norms)
    return [words[i] for i in kept], kept_vectors.astype("<f2")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("language", help="Steam language name: english, french…")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--ssh-host", default="steam")
    parser.add_argument(
        "--review-sample-pct",
        type=int,
        default=None,
        help="Share of reviews exported (default: 30 for english, 100 otherwise)",
    )
    parser.add_argument("--dim", type=int, default=300)
    parser.add_argument("--epoch", type=int, default=5)
    parser.add_argument("--min-count", type=int, default=10)
    parser.add_argument("--max-words", type=int, default=200_000)
    parser.add_argument("--threads", type=int, default=os.cpu_count() or 1)
    parser.add_argument(
        "--export-only", action="store_true", help="Stop once the corpus is exported"
    )
    parser.add_argument(
        "--reduce-only",
        action="store_true",
        help="Reuse the trained <language>.bin and only rewrite the website files",
    )
    args = parser.parse_args()

    language = args.language
    review_sample_pct = args.review_sample_pct or (30 if language == "english" else 100)
    out_dir = args.out_dir.expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    corpus_path = out_dir / f"{language}.corpus.txt"
    model_path = out_dir / f"{language}.bin"
    if args.reduce_only:
        pass
    elif corpus_path.exists():
        print(f"Reusing {corpus_path}")
    else:
        print(f"Exporting {language} corpus ({review_sample_pct}% of reviews)…")
        export_corpus(
            args.ssh_host, export_query(language, review_sample_pct), corpus_path
        )
    if args.export_only:
        return

    if args.reduce_only:
        model = fasttext.load_model(str(model_path))
    else:
        print("Training…")
        model = fasttext.train_unsupervised(
            str(corpus_path),
            model="skipgram",
            dim=args.dim,
            epoch=args.epoch,
            minCount=args.min_count,
            thread=args.threads,
        )
        model.save_model(str(model_path))

    words, counts = model.get_words(include_freq=True)
    vectors = np.stack([model.get_word_vector(word) for word in words])
    kept_words, kept_vectors = reduce_vocabulary(
        words, list(counts), vectors, args.max_words
    )

    (out_dir / f"{language}.words.txt").write_text("\n".join(kept_words) + "\n")
    kept_vectors.tofile(out_dir / f"{language}.vectors.f16")
    meta = {
        "language": language,
        "words": len(kept_words),
        "dim": args.dim,
        "dtype": "float16-le",
        "normalised": True,
        "common_directions_removed": 2,
        "review_sample_pct": review_sample_pct,
        "epoch": args.epoch,
        "min_count": args.min_count,
        "corpus_words": int(sum(counts)),
    }
    (out_dir / f"{language}.meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"Wrote {len(kept_words)} words to {out_dir}")


if __name__ == "__main__":
    main()
