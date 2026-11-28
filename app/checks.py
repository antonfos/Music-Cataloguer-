import shutil

REQUIRED_BINARIES = ("ffmpeg", "fpcalc")


def missing_binaries() -> list[str]:
    return [name for name in REQUIRED_BINARIES if shutil.which(name) is None]
