import argparse
import math
from pathlib import Path
from statistics import median
from typing import Any

from app.ai.rag.chunking.router import ChunkRouter
from app.ai.rag.parsing.registry import ParserRegistry


def collect_chunk_stats(path: Path) -> dict[str, Any]:
    elements = ParserRegistry().parse(path)
    chunks = ChunkRouter().chunk(elements)
    lengths = [len(chunk.content) for chunk in chunks]
    count = len(lengths)
    if not count:
        return {
            "chunk_count": 0,
            "min_length": None,
            "median_length": None,
            "p90_length": None,
            "max_length": None,
            "under_120_count": 0,
            "under_120_share": None,
            "lowercase_start_count": 0,
            "lowercase_start_share": None,
        }

    ordered_lengths = sorted(lengths)
    under_120_count = sum(length < 120 for length in lengths)
    lowercase_start_count = sum(
        chunk.content.lstrip()[:1].islower() for chunk in chunks
    )
    return {
        "chunk_count": count,
        "min_length": ordered_lengths[0],
        "median_length": median(ordered_lengths),
        "p90_length": ordered_lengths[math.ceil(0.9 * count) - 1],
        "max_length": ordered_lengths[-1],
        "under_120_count": under_120_count,
        "under_120_share": under_120_count / count,
        "lowercase_start_count": lowercase_start_count,
        "lowercase_start_share": lowercase_start_count / count,
    }


def _format_length(value: float | None) -> str:
    return "n/a" if value is None else f"{value:g}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Summarize chunk lengths for a document without embedding it."
    )
    parser.add_argument("file", type=Path, help="input document")
    args = parser.parse_args(argv)
    if not args.file.is_file():
        parser.error(f"not a file: {args.file}")

    stats = collect_chunk_stats(args.file)
    print(f"Chunk count: {stats['chunk_count']}")
    print(
        "Length (characters): "
        f"min={_format_length(stats['min_length'])}, "
        f"median={_format_length(stats['median_length'])}, "
        f"p90={_format_length(stats['p90_length'])}, "
        f"max={_format_length(stats['max_length'])}"
    )
    for label, count_key, share_key in (
        ("Under 120 characters", "under_120_count", "under_120_share"),
        (
            "Starts with a lowercase letter",
            "lowercase_start_count",
            "lowercase_start_share",
        ),
    ):
        share = stats[share_key]
        formatted_share = "n/a" if share is None else f"{share:.1%}"
        print(
            f"{label}: {formatted_share} "
            f"({stats[count_key]}/{stats['chunk_count']})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


