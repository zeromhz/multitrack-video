from multitrack_video.command import build_output_args, assemble_command


def test_output_args_video_only():
    args = build_output_args("out.mov", has_audio=False)
    assert args == [
        "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-flush_packets", "1",
        "-movflags", "+frag_keyframe+empty_moov+default_base_moof", "out.mov",
    ]


def test_output_args_with_audio():
    args = build_output_args("out.mov", has_audio=True)
    assert "-c:a" in args and "aac" in args and "-b:a" in args and "192k" in args
    assert args[-1] == "out.mov"


def test_assemble_prepends_ffmpeg_and_input():
    cmd = assemble_command(["-f", "avfoundation", "-i", "0"], "out.mov", has_audio=False)
    assert cmd[0] == "ffmpeg"
    assert "-f" in cmd and "avfoundation" in cmd
    assert cmd[-1] == "out.mov"


def test_assemble_custom_ffmpeg_binary():
    cmd = assemble_command([], "out.mov", has_audio=False, ffmpeg="/tmp/fake")
    assert cmd[0] == "/tmp/fake"
