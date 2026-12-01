import json
import subprocess
from pathlib import Path


class TranscodeError(RuntimeError):
    pass


def transcode_to_mp3(source: Path, destination: Path) -> None:
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(source),
                "-map",
                "0:a:0",
                "-map_metadata",
                "-1",
                "-codec:a",
                "libmp3lame",
                "-b:a",
                "192k",
                "-f",
                "mp3",
                str(destination),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise TranscodeError("ffmpeg is not installed") from exc
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.strip() or "ffmpeg failed"
        raise TranscodeError(message) from exc


def probe_audio(path: Path) -> tuple[str, int]:
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=codec_name,bit_rate",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise TranscodeError("ffprobe is not installed") from exc
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.strip() or "ffprobe failed"
        raise TranscodeError(message) from exc

    try:
        stream = json.loads(result.stdout)["streams"][0]
        codec = stream["codec_name"]
        bitrate = int(stream.get("bit_rate", 0)) // 1000
    except (json.JSONDecodeError, KeyError, IndexError, ValueError) as exc:
        raise TranscodeError("ffprobe returned invalid output") from exc

    if not bitrate:
        raise TranscodeError(f"no audio bitrate reported for {path}")
    return codec, bitrate
