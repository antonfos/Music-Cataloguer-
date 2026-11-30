import subprocess

import pytest

from app.checks import missing_binaries
from app.fingerprint import fingerprints_match, raw_fingerprint
from app.transcode import transcode_to_mp3

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(bool(missing_binaries()), reason="ffmpeg and fpcalc are required"),
]


def make_noise(path, seed):
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"anoisesrc=color=white:duration=8:seed={seed}",
            "-c:a",
            "flac",
            str(path),
        ],
        check=True,
    )


def test_transcoded_audio_has_a_similar_fingerprint(tmp_path, make_audio):
    source = tmp_path / "source.flac"
    output = tmp_path / "output.mp3"
    make_audio(source, "Song", "Artist", duration=8)
    transcode_to_mp3(source, output)

    left = raw_fingerprint(source)
    right = raw_fingerprint(output)

    assert left
    assert right
    assert fingerprints_match(left, right)


def test_different_audio_does_not_match(tmp_path):
    first = tmp_path / "first.flac"
    second = tmp_path / "second.flac"
    make_noise(first, 1)
    make_noise(second, 2)

    assert not fingerprints_match(raw_fingerprint(first), raw_fingerprint(second))
