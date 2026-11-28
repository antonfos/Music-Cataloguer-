from collections.abc import Iterator
from pathlib import Path

CHUNK_SIZE = 64 * 1024


def parse_range(value: str | None, size: int) -> tuple[int, int] | None:
    if not value:
        return None
    if not value.startswith("bytes="):
        raise ValueError("unsupported range unit")

    spec = value[6:].split(",", 1)[0].strip()
    if "-" not in spec:
        raise ValueError("invalid range")

    start_text, end_text = spec.split("-", 1)
    if start_text == "":
        if end_text == "":
            raise ValueError("invalid range")
        length = int(end_text)
        if length <= 0 or size <= 0:
            raise ValueError("range out of bounds")
        start = max(size - length, 0)
        end = size - 1
    else:
        start = int(start_text)
        end = int(end_text) if end_text else size - 1

    if size <= 0 or start < 0 or start >= size or end < start:
        raise ValueError("range out of bounds")
    return start, min(end, size - 1)


def file_chunks(path: Path, start: int, end: int) -> Iterator[bytes]:
    remaining = end - start + 1
    with path.open("rb") as handle:
        handle.seek(start)
        while remaining > 0:
            chunk = handle.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
