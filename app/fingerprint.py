import json
import subprocess
from pathlib import Path

MATCH_BIT_ERROR = 0.10
MIN_LENGTH_RATIO = 0.90


class FingerprintError(RuntimeError):
    pass


def fingerprint(path: Path) -> str:
    try:
        result = subprocess.run(
            ["fpcalc", "-json", "-length", "120", str(path)],
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise FingerprintError("fpcalc is not installed") from exc
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.strip() or "fpcalc failed"
        raise FingerprintError(message) from exc

    try:
        return json.loads(result.stdout)["fingerprint"]
    except (json.JSONDecodeError, KeyError) as exc:
        raise FingerprintError("fpcalc returned invalid output") from exc


def raw_fingerprint(path: Path) -> list[int]:
    try:
        result = subprocess.run(
            ["fpcalc", "-raw", "-json", "-length", "120", str(path)],
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError as exc:
        raise FingerprintError("fpcalc is not installed") from exc
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.strip() or "fpcalc failed"
        raise FingerprintError(message) from exc

    try:
        values = json.loads(result.stdout)["fingerprint"]
    except (json.JSONDecodeError, KeyError) as exc:
        raise FingerprintError("fpcalc returned invalid output") from exc

    if not isinstance(values, list) or not values:
        raise FingerprintError("fpcalc returned an empty fingerprint")
    return [int(value) for value in values]


def fingerprints_match(
    left: list[int],
    right: list[int],
    max_bit_error: float = MATCH_BIT_ERROR,
) -> bool:
    """Compare raw Chromaprint fingerprints with a tolerance for transcoding."""
    if not left or not right:
        return False

    common = min(len(left), len(right))
    longest = max(len(left), len(right))
    if common / longest < MIN_LENGTH_RATIO:
        return False

    different_bits = sum((a ^ b).bit_count() for a, b in zip(left, right))
    return different_bits / (common * 32) <= max_bit_error
