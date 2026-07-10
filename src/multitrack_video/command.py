from __future__ import annotations


def build_output_args(output_path: str, has_audio: bool) -> list[str]:
    args = [
        "-c:v", "libx264",
        "-crf", "18",
        "-preset", "veryfast",
        "-pix_fmt", "yuv420p",
        # Flush written packets to disk promptly: keeps the file growing in
        # near-real-time (so the stalled-recording watchdog sees liveness) and
        # limits data loss if a camera is unplugged mid-recording.
        "-flush_packets", "1",
    ]
    if has_audio:
        args += ["-c:a", "aac", "-b:a", "192k"]
    # Fragmented MOV: an empty moov is written up front and media is stored as
    # independent fragments as recording proceeds, so a file truncated by an
    # abrupt disconnect or crash stays playable up to the last complete fragment
    # (a plain MOV only writes its moov index on clean finalize). Also previews
    # in Finder / QuickLook.
    args += ["-movflags", "+frag_keyframe+empty_moov+default_base_moof"]
    args.append(output_path)
    return args


def assemble_command(
    input_args: list[str],
    output_path: str,
    has_audio: bool,
    ffmpeg: str = "ffmpeg",
) -> list[str]:
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel", "error",
        "-y",
        *input_args,
        *build_output_args(output_path, has_audio),
    ]
