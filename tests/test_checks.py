import shutil

from app.checks import missing_binaries


def test_missing_binary_is_reported(monkeypatch):
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: None if name == "fpcalc" else "/usr/bin/ffmpeg",
    )

    assert missing_binaries() == ["fpcalc"]


def test_all_binaries_present(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")

    assert missing_binaries() == []
