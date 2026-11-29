from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    mongodb_uri: str = "mongodb://localhost:27017"
    db_name: str = "music_catalog"
    music_root: Path = Path("/music")
    music_library: Path | None = None

    @property
    def default_scan_root(self) -> Path:
        return self.music_library or self.music_root

    @property
    def repo_dir(self) -> Path:
        return self.music_root / "repo"

    @property
    def trash_dir(self) -> Path:
        return self.music_root / "trash"

    @property
    def duplicates_dir(self) -> Path:
        return self.music_root / "duplicates"

    @property
    def exports_dir(self) -> Path:
        return self.music_root / "exports"


@lru_cache
def get_settings() -> Settings:
    return Settings()
