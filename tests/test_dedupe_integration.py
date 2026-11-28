import pytest

from app.checks import missing_binaries
from app.dedupe import find_duplicate_groups, resolve_group
from app.library import import_files
from app.scan import scan_folder
from app.transcode import transcode_to_mp3

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(bool(missing_binaries()), reason="ffmpeg and fpcalc are required"),
]


def test_duplicate_across_mp3_and_flac_is_trashed(settings, db, make_audio):
    inbox = settings.music_root / "inbox"
    make_audio(inbox / "a.flac", "Song", "Artist", "Album", "1999", "Rock", "3")
    transcode_to_mp3(inbox / "a.flac", inbox / "b.mp3")

    scan = scan_folder(settings, db, inbox)
    assert scan.added == 2

    documents = list(db.files.find().sort("path", 1))
    assert len({document["fingerprint"] for document in documents}) == 1

    results = import_files(
        settings,
        db,
        [document["_id"] for document in documents],
        original_policy="trash",
    )
    assert sorted(result.status for result in results) == ["duplicate", "imported"]

    groups = find_duplicate_groups(db)
    assert len(groups) == 1
    group = groups[0]
    assert group.keeper.kind == "track"
    assert len(group.duplicates) == 1

    duplicate = group.duplicates[0]
    assert duplicate.filename == "b.mp3"
    assert group.wasted_bytes == duplicate.size

    result = resolve_group(settings, db, group.fingerprint, "trash")

    assert result.size_bytes == duplicate.size
    assert not (inbox / "b.mp3").exists()
    assert (settings.trash_dir / "inbox" / "b.mp3").exists()
    assert db.tracks.count_documents({}) == 1
    assert find_duplicate_groups(db) == []
