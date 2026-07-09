from pathlib import Path

from multitrack_video.cli import parse_args


def test_default_output_dir():
    args = parse_args([])
    assert args.output == Path("recordings")


def test_custom_output_dir():
    args = parse_args(["-o", "/data/caps"])
    assert args.output == Path("/data/caps")


def test_long_flag():
    args = parse_args(["--output", "clips"])
    assert args.output == Path("clips")
