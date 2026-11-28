import json
import subprocess
from pathlib import Path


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
