from __future__ import annotations

import argparse
from pathlib import Path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="multitrack-video",
        description="Record H.264 video from multiple cameras at once.",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("recordings"),
        help="Directory to save recordings (default: ./recordings).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    from .app import MultitrackApp

    MultitrackApp(output_dir=args.output).run()
    return 0
