# Music Catalog

Local tool for cataloging, deduplicating, normalising and playing an MP3/FLAC music collection.

The collection is indexed in MongoDB, duplicates are detected by audio fingerprint, non-MP3 files are converted to MP3 192 kbps, tags and file names are standardised, and everything is played from a browser. A single repository is built under one folder, with optional cleanup of the original files.

## Status

Phase 0 complete: application skeleton, external MongoDB connection, health check, Docker dev/prod stacks and test harness. Feature work continues through the phases in [Docs/PLAN.md](Docs/PLAN.md); the data model is in [Docs/Schema.md](Docs/Schema.md).

## Planned features

- Scan a folder and catalog title, artist, album, year, genre, duration and location.
- Detect duplicate recordings across MP3 and FLAC using Chromaprint fingerprints.
- Convert FLAC and other lossless sources to MP3 192 kbps. Existing MP3 files are copied without re-encoding.
- Clean tags, remove comments, and write `Artist - Title.mp3` under `<repo>/<Artist>/`.
- Move originals to a trash folder by default, or delete them only after the repository copy is verified.
- Browse, search and filter the library, and stream tracks in the browser.
- Create playlists and export them as `.m3u8` plus copied tracks.

## Stack

- Python 3.12+, FastAPI, Jinja2, HTMX
- MongoDB (external, not run by Docker)
- mutagen for tags, ffmpeg for transcoding, Chromaprint (`fpcalc`) for fingerprints
- Docker Compose for development and production

## Repository layout

```
app/                application package
tests/              pytest suite
bin/                start, stop and maintenance scripts
Docs/               plan and database schema
compose.dev.yml     development stack
compose.prod.yml    production stack
Dockerfile          multi-stage image
.env.example        configuration template
```

Media lives outside the repository, in a host folder mounted at `/music`:

```
music/
  repo/<Artist>/<Artist> - <Title>.mp3
  trash/
  duplicates/
  exports/<playlist>/
```

## Configuration

Copy `.env.example` to `.env` and adjust:

| Variable | Default | Purpose |
|----------|---------|---------|
| `MONGODB_URI` | `mongodb://host.docker.internal:27017` | External MongoDB connection string |
| `DB_NAME` | `music_catalog` | Database name |
| `MUSIC_ROOT` | `./music` | Host folder mounted at `/music` |
| `APP_PORT` | `8000` | Host port for the web UI |

The database name is `music_catalog`; tests use `music_catalog_test`.

MongoDB is never started by Compose. On Linux, the app container reaches a database running on the Docker host through `host.docker.internal:host-gateway`. For a remote database, use its normal URI. A database bound only to `127.0.0.1` on the host is not reachable from the container; bind it to an interface Docker can reach or point `MONGODB_URI` at a remote server.

## Running

```bash
cp .env.example .env
mkdir -p music/repo music/trash music/duplicates music/exports
bin/start.sh dev
```

Open <http://127.0.0.1:8000>.

Production uses the same image without a source mount and binds only to localhost:

```bash
bin/start.sh prod
bin/stop.sh prod
```

Development mounts `./app`, enables uvicorn reload, and includes test dependencies.

## Maintenance

```bash
bin/maintenance.sh status
bin/maintenance.sh health
bin/maintenance.sh logs
bin/maintenance.sh test
bin/maintenance.sh backup
bin/maintenance.sh restore backups/music_catalog-20261128-120000.archive.gz
bin/maintenance.sh prune
```

`backup` uses a local `mongodump` when available, otherwise a one-off `mongo:8` container on host networking. Override the tools image with `MONGO_TOOLS_IMAGE`.

## Safety

- Originals are moved to `trash/` by default. Permanent deletion is an explicit choice.
- A source file is removed only after the repository copy exists and its fingerprint matches.
- Import supports a dry run.
- Playlist export copies files; the repository remains the source of truth.

## Documentation

- [AGENT.md](AGENT.md) - purpose, requirements and coding standards
- [Docs/PLAN.md](Docs/PLAN.md) - decisions, architecture and phases
- [Docs/Schema.md](Docs/Schema.md) - MongoDB collections and indexes

## Testing

```bash
bin/maintenance.sh test
```

The suite uses pytest and mongomock for unit tests. Integration tests generate short audio fixtures with ffmpeg and require `fpcalc`; both binaries are installed in the application image.
