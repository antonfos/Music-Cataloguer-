# Music Catalog

Local tool for cataloging, deduplicating, normalising and playing an MP3/FLAC music collection.

The collection is indexed in MongoDB, duplicates are detected by audio fingerprint, non-MP3 files are converted to MP3 192 kbps, tags and file names are standardised, and everything is played from a browser. A single repository is built under one folder, with optional cleanup of the original files.

## Status

Phase 6 complete: scanning, tag normalisation, FLAC-to-MP3 transcoding, import, duplicate review, a searchable library with a persistent browser player, playlists with `.m3u8` export, a Tailwind CSS interface, and end-to-end tests. The design is in [Docs/PLAN.md](Docs/PLAN.md) and the data model in [Docs/Schema.md](Docs/Schema.md).

## Features

- Scan any folder the app can read and catalog title, artist, album, year, genre, duration and location.
- Detect duplicate recordings across MP3 and FLAC using Chromaprint fingerprints.
- Review duplicate groups and keep, move, trash or delete the extra copies without removing the repository track.
- Convert FLAC and other lossless sources to MP3 192 kbps. Existing MP3 files are copied without re-encoding.
- Clean tags, remove comments, and write `Artist - Title.mp3` under `<repo>/<Artist>/`.
- Move originals to a trash folder by default, or delete them only after the repository copy is verified.
- Browse, search and filter the library by artist, album, genre and year.
- Play tracks with a persistent player bar and queue, streamed with HTTP range support.
- Open a track detail page and remove it from the catalog without deleting the file.
- Create, rename and delete playlists, add and remove tracks, and reorder them.
- Export a playlist as `.m3u8` plus copied tracks, with missing files reported.

## Stack

- Python 3.12+, FastAPI, Jinja2, plain HTML forms, HTML5 audio
- MongoDB (external, not run by Docker)
- mutagen for tags, ffmpeg for transcoding, Chromaprint (`fpcalc`) for fingerprints
- Tailwind CSS v4, compiled to a committed stylesheet
- Docker Compose for development and production

## Requirements

- Docker with Compose for the normal container workflow.
- An external MongoDB 8 server reachable from the app container. Compose never starts a database.
- `ffmpeg` and Chromaprint `fpcalc` for transcoding and fingerprints. Both are installed in the application image.
- Python 3.12+ and `uv` only if you run the CLI, tests or the app directly on the host. On the host you must install `ffmpeg` and `fpcalc` yourself, for example `ffmpeg libchromaprint-tools` on Debian/Ubuntu or `ffmpeg chromaprint` with Homebrew.
- A host folder for repository output (`./music` by default) and a readable and writable music library (`$HOME/Music` by default). Compose does not create the music library; create it or point `MUSIC_LIBRARY` at an existing folder.

## Repository layout

```
app/                application package
tests/              pytest suite
bin/                start, stop and maintenance scripts
Docs/               plan and database schema
compose.dev.yml     development stack
compose.prod.yml    production stack
Dockerfile          multi-stage image
package.json        Tailwind CSS build tooling
.env.example        configuration template
```

Repository outputs live outside the code repository, in a host folder mounted at `/music`:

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
| `MUSIC_ROOT` | `./music` | Host folder mounted at `/music`; holds the repository, trash, duplicates and exports. It does not limit which folders can be scanned |
| `MUSIC_LIBRARY` | `$HOME/Music` | Host music library mounted at the same path inside the container, so the scan picker can reach it. It must be readable and writable |
| `APP_PORT` | `8000` | Host port for the web UI |
| `PUID` | current user | UID the container runs and writes files as |
| `PGID` | current group | GID the container runs and writes files as |

The database name is `music_catalog`; tests use `music_catalog_test`.

The default `MUSIC_LIBRARY` is `$HOME/Music`. That folder must exist before starting, because Compose does not create it; set `MUSIC_LIBRARY` to another existing folder if yours is elsewhere.

The container runs as `PUID:PGID`, so files written to the mounted music folder stay owned by your user instead of root. `bin/start.sh` and `bin/maintenance.sh` default both values to the UID/GID of whoever runs them; set them explicitly in `.env` if the stack runs as a different user or through a scheduler.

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

## Scanning

Open `http://127.0.0.1:8000/scan` and use Browse... to pick a folder from those visible to the app. The selected path is filled into the editable field. The same page and the CLI both accept a typed path.

Both stacks mount your host music library at the same path, `$HOME/Music` by default. The scan page opens there and the picker has a **Music library** shortcut. Set `MUSIC_LIBRARY` in `.env` to use a different host folder. The mount is read-write because the default original policy moves files to `trash/`; a read-only mount would break trash and delete.

Run the CLI inside the container:

```bash
docker compose -f compose.dev.yml exec app python -m app scan /music/inbox
```

Outside Docker, with `MUSIC_ROOT` and `MONGODB_URI` set:

```bash
python -m app scan ./music/inbox
python -m app scan ~/Downloads/album
```

The folder can be any directory the app can read. It does not have to be under `MUSIC_ROOT`.

Inside Docker, the app only sees mounted paths. `/music` and `$HOME/Music` are mounted by default. To scan another host folder, set `MUSIC_LIBRARY` to it and restart, or add a bind mount to the app service in `compose.dev.yml` and `compose.prod.yml`, then use the container path:

```yaml
    volumes:
      - /home/you/Downloads:/downloads:ro
```

```bash
docker compose -f compose.dev.yml exec app python -m app scan /downloads
```

Supported formats are `.mp3` and `.flac`. Scans skip the configured `repo`, `trash`, `duplicates` and `exports` folders, and scanning any of those folders or a subfolder is rejected. New files are stored as `pending`. Sources outside `MUSIC_ROOT` import normally; if their originals are trashed or moved as duplicates, they go under `trash/external/` or `duplicates/external/`.

## Importing

Open `http://127.0.0.1:8000/import` to review pending files, choose an original policy and optionally run a dry run. The page shows up to 200 pending files. When more are waiting, an **Import all** button processes every pending file instead of only the visible page. The same flow is available from the CLI:

```bash
docker compose -f compose.dev.yml exec app python -m app import --dry-run
docker compose -f compose.dev.yml exec app python -m app import --originals trash
docker compose -f compose.dev.yml exec app python -m app import --originals keep --limit 10
```

Selected paths restrict the run to matching catalog entries. Without paths, every pending file is imported.

The web import runs in the background. After you submit, the progress page shows how many files have been processed, a progress bar, the file currently being imported, and any files that failed in this run. It refreshes itself until the results are ready. Large FLAC files can take a while to transcode.

Import workers run inside the app process, so restarting the server stops a running import. On startup the job is marked `interrupted` with an explanation, partial `.part` files are removed, already imported files are kept, and the rest stay pending. Start the import again to continue with the remaining files.

While a job is running, **Stop after current file** requests a stop. The file already being processed finishes, the remaining files stay pending, and the progress page returns to the pending list with a notice.

For each file:

- A fingerprint already present in `tracks` marks the file `duplicate` and skips it.
- An MP3 is copied and retagged; a FLAC is transcoded to MP3 192 kbps with `ffmpeg`.
- Only the audio stream is used for transcoding. Embedded artwork, including corrupt cover images, is ignored rather than failing the import.
- Tags are rewritten from the normalised values, comments are removed, and the file is written as `<repo>/<Artist>/<Artist> - <Title>.mp3`.
- The output must report MP3 with the expected bitrate and a matching fingerprint before it is accepted. Exact matches pass directly; transcoded audio is compared with a small tolerance so normal FLAC-to-MP3 variation does not look like a different recording.
- The original is kept, moved to `trash/`, or deleted according to the chosen policy, and only after the verified copy exists.

A failed import leaves the file `pending` with an `error` message so it can be retried. The import page shows those errors and counts them, so they are not mistaken for completed files. Import status and counts are printed by the CLI and shown on the results page.

## Duplicates

Open `http://127.0.0.1:8000/duplicates`. Files and repository tracks are grouped by fingerprint. File copies inside the repository are never treated as duplicates, even if one was scanned directly. Each group shows the copy that will be kept and every extra copy, with the total wasted size.

A group with a repository track always keeps that track. A group without one keeps the first file until it is imported. For each group choose:

- Keep all copies: record the decision and leave the files in place.
- Move duplicates to folder: move them to `duplicates/`, preserving the source subfolder.
- Move duplicates to trash: move them to `trash/`.
- Delete duplicates permanently: remove them.

Dry run shows the planned duplicates without changing anything. Resolved files are recorded with `resolution` and no longer appear; the repository track and any playlist references are untouched. Name collisions in the destination get ` (2)`, ` (3)`.

To apply one action to every group, choose an action in **Process all duplicate groups** at the top of the page and select **Process all duplicates**. The cleanup runs in the background; the progress page shows the current group and a summary of groups, copies, size and errors. A dry run is available, only one bulk cleanup runs at a time, and a server restart marks the run interrupted while keeping groups already handled.

## Library and player

Open `http://127.0.0.1:8000/library`, which is also the home page. Search matches title, artist and album, and the artist, album, genre and year filters can be combined with the search. Choosing any filter applies it immediately. Results are sorted by artist, album, track and title, 50 per page.

Each row has a Play button that starts the page as the queue. The player bar stays at the bottom of every page, supports previous/next and the native audio controls, and stores the queue and position in browser storage so it can resume after navigation.

The stream endpoint is `/tracks/<id>/stream`. It returns `206 Partial Content` with `Content-Range` for range requests, so seeking works without downloading the whole file.

A track detail page shows the metadata and file path, plays the track, and can remove it from the catalog. Removal deletes only the `tracks` record; the repository file stays on disk. Removal is refused while a playlist references the track.

## Playlists and export

Open `http://127.0.0.1:8000/playlists` to create a playlist. Names are unique. A playlist stores an ordered list of track IDs, so renaming or deleting a playlist never changes the library.

On a playlist page, search the library and add tracks, then use Up and Down to reorder, Remove to drop a track, and Play playlist to start it in the player. Tracks that were removed from the catalog are listed separately and can be cleaned out of the playlist.

Export writes to a folder under `music/exports/`. The folder must resolve inside that directory; `..` and absolute paths elsewhere are rejected. Each export:

- copies the available tracks with collision-safe names such as `Artist - Title (2).mp3`;
- writes `<playlist>.m3u8` with relative filenames, in playlist order;
- reports tracks whose files are missing or whose catalog record was removed, and leaves them out of the playlist file.

The repository remains the source of truth; export only copies files.

## Interface and CSS

The UI uses Tailwind CSS v4 with a small set of component classes in `app/web/static/src/input.css`. The compiled stylesheet `app/web/static/app.css` is committed because the development stack bind-mounts `./app`.

Rebuild it after changing templates or the Tailwind source:

```bash
bin/build-css.sh
```

The script installs the pinned `@tailwindcss/cli` version from `package.json` and runs it in `node:22-alpine`, so the host does not need a compatible Node version.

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
- Duplicate resolution supports a dry run, and the repository track is never removed.
- Removing a track from the catalog keeps the file on disk and is blocked while a playlist references it.
- Imported files are written as your host user, so the music folder stays manageable without root.
- Playlist export copies files; the repository remains the source of truth.
- Scanning outside `MUSIC_ROOT` is supported. Originals moved to trash or duplicates are kept under an `external/` subfolder.

## Documentation

- [AGENT.md](AGENT.md) - purpose, requirements and coding standards
- [Docs/PLAN.md](Docs/PLAN.md) - decisions, architecture and phases
- [Docs/Schema.md](Docs/Schema.md) - MongoDB collections and indexes

## Testing

```bash
bin/maintenance.sh test
```

The suite uses pytest and mongomock for unit tests. Integration tests generate short audio fixtures with ffmpeg and require `fpcalc`; both binaries are installed in the application image, and the integration tests are skipped when they are missing. The end-to-end test drives a scan, import, duplicate resolution and playlist export through the web routes.

After changing templates, run `bin/build-css.sh` before `bin/maintenance.sh test` so the committed stylesheet matches the markup.
