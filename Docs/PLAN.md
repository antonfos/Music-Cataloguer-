# Development Plan

Status: complete (2026-11-30). All phases are implemented and tested.

## Resolved decisions

| # | Topic | Decision | Why |
|---|-------|----------|-----|
| 1 | User interface | Local web app: FastAPI + Jinja2 + plain HTML forms, HTML5 audio | Fastest to build and test; browser gives playback for free |
| 2 | Duplicate detection | Chromaprint audio fingerprint (`fpcalc`) stored in Mongo | Catches the same recording across formats, bitrates and bad tags |
| 3 | Tag source | Clean and normalise existing tags only; no online lookup | Deterministic, no network dependency or match errors |
| 4 | Transcoding | Non-MP3 (FLAC etc.) transcoded to MP3 192 kbps; existing MP3 files are copied without re-encoding | Avoids lossy-to-lossy re-encoding; keeps repository uniform |
| 5 | Originals | Moved to a trash folder by default; permanent delete only on explicit choice. Import supports dry-run | Reversible; protects against bad scans |
| 6 | Playlist export | `.m3u8` file plus copied tracks in the target folder | Portable to other players |
| 7 | Audio formats in scope | `.mp3`, `.flac` (others reported and skipped) | Matches the stated music folder contents; add formats later |
| 8 | Database | External MongoDB configured by `MONGODB_URI`, database `music_catalog`, via `pymongo` | Simple synchronous driver; FastAPI runs sync endpoints in a threadpool |
| 9 | Python | 3.12+, dependencies managed with `uv` / `pyproject.toml` | Current idiomatic setup |
| 10 | Repository layout | `<repo>/<Artist>/<Artist> - <Title>.mp3`; name collisions get ` (2)`, ` (3)` | Matches requirements 4 and 20-22 |
| 11 | Unknown metadata | Missing artist becomes `Unknown Artist`; missing title falls back to the source filename stem; missing year/genre stay empty | Nothing is invented |
| 12 | Deletion safety | Original is deleted/trashed only after the repository copy exists and its fingerprint matches the source; exact matches pass directly and transcodes are compared with a small bit-error tolerance | Proves the copy before destructive action without rejecting normal FLAC-to-MP3 variation |
| 13 | Packaging | Multi-stage `Dockerfile` with `dev` (reload, test deps, source bind mount) and `prod` (slim, no reload) targets | One image definition, two run modes |
| 14 | Orchestration | `compose.dev.yml` and `compose.prod.yml`; only the app runs in Docker | MongoDB is external as required |
| 15 | MongoDB | External server configured by `MONGODB_URI` in `.env`; Linux containers reach a host Mongo via `host.docker.internal:host-gateway` | Keeps data outside Docker; no database container |
| 16 | Media storage | Host music root bind-mounted at `/music`; repository `/music/repo`, trash `/music/trash`, duplicates `/music/duplicates`, exports `/music/exports`. Container paths are fixed in both modes | Music survives rebuilds and catalog paths stay valid across dev and prod |
| 17 | Operations | `bin/start.sh`, `bin/stop.sh`, `bin/maintenance.sh` (status, health, logs, shell, test, backup, restore, prune) | One entry point per routine task |
| 18 | Scan sources | Any folder path the app can read can be scanned, not only `MUSIC_ROOT`. The scanner still skips the configured `repo`, `trash`, `duplicates` and `exports` folders. Both stacks bind-mount the host music library (`MUSIC_LIBRARY`, default `$HOME/Music`) at the same path, so the picker can reach it without extra setup. Other host folders must be bind-mounted. Sources outside `MUSIC_ROOT` are moved under `external/` when trashed or deduplicated | The user chooses the folder; the default mount makes their own library reachable, while other host paths stay an operational concern |
| 19 | File ownership | Containers run as `PUID:PGID`, defaulting to the invoking user's UID/GID; `bin/` scripts export them | Files written to the host music folder stay owned by the user, not root |
| 20 | Duplicate resolution | The repository track is always the keeper. Extra copies can be kept, moved to `duplicates/`, moved to `trash/`, or deleted; each decision is recorded on the `files` document and applied once. Tracks are never removed | Protects the canonical repository and playlist references while still allowing space recovery |
| 21 | Library search | Case-insensitive substring match on title, artist and album, plus exact artist/album/genre/year filters and 50-per-page pagination | Simple, predictable search that works with both MongoDB and the test mock |
| 22 | Player and streaming | Fixed player bar on every page, queue and position in `localStorage`, audio served by `/tracks/<id>/stream` with HTTP range responses | Keeps playback state across navigation without an SPA, and allows seeking |
| 23 | Playlist model | Playlists store an ordered `track_ids` array and a unique name; deleting a playlist never touches the library | Order is explicit and simple, and playlist operations stay independent of track data |
| 24 | Playlist export | Export folders must resolve under `/music/exports`; the `.m3u8` uses relative filenames and copies are collision-safe; missing files and removed tracks are reported and omitted | Produces a portable folder without leaking writes outside the music root |
| 25 | Styling | Tailwind CSS v4 compiled with the pinned CLI in `node:22-alpine`; the generated `app.css` is committed because dev bind-mounts `./app` | Works with the host's older Node and keeps the runtime image free of Node |
| 26 | Import progress | An import runs as a tracked `imports` job in a background thread. The progress page shows `processed / total`, a progress bar and refreshes every 2 seconds until it redirects to the results | Importing and transcoding can be slow; the user needs visible progress without an SPA or websocket |
| 27 | Bulk duplicate cleanup | The Duplicates page offers one required action at the top, applied to every group as a tracked `dedupe_runs` job. The progress page shows the current group and a summary; only one run is allowed at a time, dry run is available, and startup marks a running job interrupted | Cleaning many groups one by one is slow; a single tracked job gives progress and a summary without an SPA, and the one-run guard keeps destructive work predictable |

Deferred (not in initial scope): multi-disc numbering, online metadata enrichment, additional formats (`.m4a`, `.ogg`, `.wav`), remote access/authentication, parallel scanning, registry publishing, CI.

## Architecture

Single Python package, one process, packaged as a Docker image.

```
Dockerfile          multi-stage: dev, prod
compose.dev.yml     app only, reload, source mount
compose.prod.yml    app only, restart policy, no source mount
.env.example        MONGODB_URI, MUSIC_ROOT, APP_PORT, PUID, PGID
bin/
  start.sh          build and start dev or prod
  stop.sh           stop the stack
  maintenance.sh    status, health, logs, shell, test, backup, restore, prune
  build-css.sh      compile Tailwind in node:22-alpine
app/
  config.py       env settings (Mongo URI, repo path, trash path)
  db.py           Mongo client, indexes
  tags.py         read/write tags (mutagen)
  normalise.py    clean tags, sanitise names, choose artist folder and filename
  fingerprint.py  fpcalc wrapper
  transcode.py    ffmpeg wrapper
  scan.py         walk folders, fingerprint, record pending files
  library.py      import pending files into repository
  dedupe.py       group files by fingerprint, apply user decisions
  catalog.py      library search, filters, pagination, catalog removal
  playlists.py    playlist CRUD and export
  web/
    routes.py     HTML pages + JSON endpoints
    streaming.py  HTTP range parsing and file chunks
    templates/
    static/       app.css (generated), src/input.css, player.js
package.json      Tailwind CLI version and scripts
tests/
Docs/
  PLAN.md
  Schema.md
```

External binaries: `ffmpeg` and `fpcalc` (chromaprint). The app checks both at startup and reports a clear error if missing.

## Data flow

1. User enters any source folder the app can read. A scan walks it (skipping `repo`, `trash`, `duplicates`, `exports`), reads tags and duration with mutagen, computes a fingerprint with `fpcalc`, and stores one `files` document per path with status `pending`.
2. The review screen lists pending files, flags files whose fingerprint already exists in `tracks`, and flags files with missing tags.
3. User selects files and starts an import. For each file:
   - MP3: copy to a temp file and rewrite tags.
   - FLAC/other: transcode the first audio stream to 192 kbps MP3 with `ffmpeg -map 0:a:0 -map_metadata -1`, then write tags.
   - Write `Artist`, `Title`, `Album`, `Track`, `Year`, `Genre`; remove comments.
   - Move to `<repo>/<Artist>/<Artist> - <Title>.mp3`, resolving collisions.
   - Insert a `tracks` document and mark the `files` document `imported`.
   - Apply the chosen original policy: keep, move to trash, or delete.
4. Duplicate review groups files and tracks by fingerprint. The repository track is always kept; per group the user keeps all copies, moves the extras to `duplicates/`, moves them to `trash/`, or deletes them. The decision is recorded so the group is not shown again.
5. Library and player read from `tracks`. Search and exact filters select a page of 50 tracks; the player streams each track through a range-capable endpoint and keeps its queue and position in browser storage.
6. A scan root can be any directory the app can read. Files outside `MUSIC_ROOT` import normally; when their originals are trashed or moved as duplicates, they are stored under `trash/external/` or `duplicates/external/` with collision-safe names.
7. Playlists store track references only. Export writes `.m3u8` plus copies of the tracks.

## Deployment

Two modes, one image definition. MongoDB is external in both.

| | Development | Production |
|---|---|---|
| Compose file | `compose.dev.yml` | `compose.prod.yml` |
| Dockerfile target | `dev` | `prod` |
| Source | `./app` bind-mounted | baked into image |
| Server | uvicorn `--reload` | uvicorn, no reload |
| Port | `8000:8000` | `127.0.0.1:8000:8000` |
| Restart | none | `unless-stopped` |

- `MONGODB_URI` points at the external MongoDB. Compose adds `extra_hosts: ["host.docker.internal:host-gateway"]` so a Mongo running on the Docker host is reachable on Linux.
- `MUSIC_ROOT` is a host path bind-mounted at `/music`; the app always uses `/music/repo`, `/music/trash`, `/music/duplicates` and `/music/exports` inside the container. Source folders are scanned from `/music`, skipping those four subfolders. Exports are written under `/music/exports`.
- Configuration lives in `.env` (template in `.env.example`). Defaults: `MONGODB_URI=mongodb://host.docker.internal:27017`, `MUSIC_ROOT=./music`, `APP_PORT=8000`, `PUID`/`PGID` set to the invoking user by the `bin/` scripts.
- Both compose files run the container as `PUID:PGID`, so repository, trash and export files are owned by the host user. pytest writes its cache to `/tmp/pytest_cache` to avoid writing into the bind-mounted source tree.
- The app exposes `GET /health`, which pings Mongo. `start.sh` waits for it and fails with a clear message if the external database is unreachable.

Scripts:

| Command | Purpose |
|---------|---------|
| `bin/start.sh [dev\|prod]` | Build, start, wait for health, print URL |
| `bin/stop.sh [dev\|prod] [--clean]` | Stop the stack; `--clean` also removes built images |
| `bin/maintenance.sh status` | Container state |
| `bin/maintenance.sh health` | App and Mongo health |
| `bin/maintenance.sh logs [service]` | Follow logs |
| `bin/maintenance.sh shell [service]` | Shell in a running container |
| `bin/maintenance.sh test` | Run pytest in the dev image |
| `bin/maintenance.sh backup` | `mongodump` to `backups/` |
| `bin/maintenance.sh restore <file>` | `mongorestore` with confirmation |
| `bin/maintenance.sh prune` | Remove dangling images |

Backups use a local `mongodump` when installed, otherwise a one-off `mongo:8` container on host networking. Override the tools image with `MONGO_TOOLS_IMAGE`.

## Phases

### Phase 0 - Scaffolding
Status: complete (2026-11-28). 12 tests pass locally and in the dev image. Both `dev` and `prod` stacks reach healthy against an external MongoDB 8.0, and indexes are created on startup.
- `pyproject.toml`, package skeleton, config, Mongo connection and index creation.
- Multi-stage `Dockerfile`, `compose.dev.yml`, `compose.prod.yml`, `.env.example`, `.dockerignore`.
- `bin/start.sh`, `bin/stop.sh`, `bin/maintenance.sh`; both compose files use an external Mongo.
- `/health` endpoint that pings Mongo.
- Startup check for `ffmpeg` and `fpcalc`.
- Tests: config parsing, index creation, health endpoint with a mocked Mongo.
- Proof: `bin/start.sh dev` reaches healthy against an external Mongo, `bin/stop.sh dev` stops cleanly.

### Phase 1 - Scan and catalog
Status: complete (2026-11-28). 25 tests pass in the dev image, including a real MP3/FLAC scan. CLI and web scans were verified against the external MongoDB; re-scans skip known paths, and test records were removed afterwards.
- Folder walk over `.mp3` and `.flac`, skip already-known paths and the repository, trash, duplicates and export folders.
- Read tags/duration (mutagen) and fingerprint (`fpcalc -json`).
- Persist `files` records with status `pending`; persist a `scans` progress record.
- CLI: `python -m app scan <folder>` and web scan page.
- Tests: scan a fixture folder, correct counts, re-scan is idempotent, unsupported files reported.

### Phase 2 - Normalise, transcode, import
Status: complete (2026-11-28). 47 tests pass locally and in the dev image, including real FLAC transcodes and MP3 copies. End-to-end scan, dry-run, CLI import and web import were verified against the external MongoDB; FLAC output was 192 kbps, MP3 output kept its 128 kbps bitrate, comments were removed, originals moved to trash, and test records/files were cleaned up afterwards. Container-written files were confirmed owned by the host UID/GID.
- Tag normalisation: collapse whitespace, preserve casing, fall back to the filename stem for a missing title, use `Unknown Artist` for a missing artist, and clear every other frame including comments.
- MP3 copy path and FLAC transcode path (`-map 0:a:0`, `-map_metadata -1`, libmp3lame 192k); verify output with `ffprobe` (codec mp3, 180-200 kbps for transcodes).
- Filename and artist-folder sanitising; collision handling with ` (2)`, ` (3)`.
- Import one file or a batch; dry-run mode reports planned destinations without changing anything.
- Fingerprint lookup marks files already in `tracks` as `duplicate` and skips them.
- Original policy: keep, trash, delete; the output fingerprint must match the source before the original is touched. Exact matches pass; transcoded audio uses a 10% bit-error tolerance and a 90% length check. Failed imports stay `pending` with an error so they can be retried.
- Tests: tags on output, path layout, collision names, dry-run changes nothing, duplicate detection, trash/delete behaviour, fingerprint mismatch safety.

### Phase 3 - Duplicate resolution
Status: complete (2026-11-28). 70 tests pass locally and in the dev image. An end-to-end MP3/FLAC pair was scanned, imported, listed on `/duplicates`, dry-run, and trashed through the web UI against the external MongoDB; the repository track remained and all test data was cleaned up.
- Group `files` and `tracks` by fingerprint; ignore resolved files and missing source paths; count duplicate copies and wasted bytes.
- Keep the repository track as the canonical copy. A group without a track keeps its first file until import.
- Web group view with per-group decision: keep all copies, move duplicates to `duplicates/`, move them to `trash/`, or delete them.
- Dry-run mode reports the planned copies and size without changing files or records.
- Resolved files get `resolution`, `resolved_at` and, for removed copies, status `skipped`; a resolved group is not shown again.
- Tests: grouping across MP3/FLAC of the same audio, all four actions, collision-safe destinations, dry-run changes nothing, decisions applied once, missing sources ignored, no track removed while referenced by a playlist.

### Phase 4 - Library, search, player
Status: complete (2026-11-28). 104 tests pass locally and in the dev image. A real MP3 was scanned, imported, searched, opened, range-streamed and removed from the catalog through the running dev stack against the external MongoDB; the file remained on disk and all test data was cleaned up.
- Library page with case-insensitive title/artist/album search, exact artist/album/genre/year filters, and 50-per-page pagination.
- Track detail page with metadata, file path, playback and catalog removal; removal keeps the file and is blocked while a playlist references the track.
- `/tracks/<id>/stream` returns `200` for a full file and `206` with `Content-Range` for range requests; invalid ranges return `416` and unknown or missing tracks return `404`.
- Fixed player bar on every page with previous/next, native audio controls, a queue from the current result page, and queue/position persisted in `localStorage`.
- Tests: search and filters, pagination and clamping, catalog removal, playlist guard, range parsing, full and partial streams, unknown tracks, real MP3 range streaming.

### Phase 5 - Playlists and export
Status: complete (2026-11-29). 188 tests pass locally and in the dev image. Two real MP3s were scanned and imported through the dev stack against the external MongoDB; a playlist was created, tracks added, reordered and renamed, then exported. The `.m3u8` listed the reordered tracks with relative filenames, the copies were host-owned, a deleted source file was reported as missing and omitted, and the playlist was deleted. All test data was cleaned up.
- Playlist list, create, detail, rename and delete; unique names enforced by a unique index.
- Add and remove tracks, move them up and down, and list tracks that were removed from the catalog.
- Export to a folder under `/music/exports`, with collision-safe copies, an ordered `.m3u8` using relative filenames, and reporting for missing files and removed tracks.
- Interface rewritten with Tailwind CSS v4; the compiled stylesheet is committed and built with `bin/build-css.sh`.
- `ensure_indexes` upgrades a pre-existing non-unique playlist name index and refuses to do so when duplicate names already exist.
- Tests: playlist CRUD, ordering and boundaries, duplicate names, export paths and collisions, missing files and removed tracks, web routes, real MP3 export, index migration.

### Specification update - scan any local folder
Status: complete (2026-11-29). A real MP3 in `/tmp/outside-scan`, outside `/music`, was scanned and imported through the dev stack against the external MongoDB. The repository copy was created and the original moved to `trash/external/`; all test data was cleaned up.
- Scan validation accepts any directory the app can read and still rejects the configured output folders.
- Sources outside `MUSIC_ROOT` import normally; originals and duplicate copies are moved under `external/` in trash or duplicates.
- Inside Docker, host folders must be bind-mounted; the scan page and README explain this.
- The scan page has a server-side folder browser. It lists directories the app can see, hides the configured output folders, and fills the selected path into the editable input.
- Both stacks mount the host music library at the same path (`MUSIC_LIBRARY`, default `$HOME/Music`). The scan page defaults there and the picker has a Music library shortcut; the mount is read-write so trash and delete keep working. A headless Chrome run opened the picker, listed `/home/antonf/Music`, navigated into a subfolder and filled the selected path into the scan field.

### Import progress
Status: complete (2026-11-29). 188 tests pass locally and in the dev image.
- Submitting the import form creates an `imports` job and redirects to `/import/<id>` instead of blocking on the request.
- The progress page shows `processed / total`, a progress bar, and an error if the job fails; it refreshes every 2 seconds while running and redirects to the results when complete.
- `import_files` accepts an `on_progress` callback, which the job uses to record each result as soon as it finishes.
- Tests: callback ordering, job creation and redirect, progress counts and refresh markup, completion redirect, error display, unknown job.

### Bug fix - library filters
Status: complete (2026-11-29). 188 tests pass locally and in the dev image.
- The filter form submitted empty selects, including `year=`, which FastAPI rejected as a 422 JSON error. Empty values are now accepted and treated as no filter.
- Artist, album, genre and year selects submit the form automatically, so choosing a value filters the list immediately.
- An invalid year renders an inline message instead of a JSON error.
- Tests cover each filter, combined filters, empty form values, invalid years and the auto-submit markup.
- Verified in the running app: selecting artist, album, genre and year each narrowed the library to one matching track, text search returned the track without a JSON error, and Clear restored the full list.

### Bug fix - import fingerprint verification
Status: complete (2026-11-30). 188 tests pass locally and in the dev image.
- The 33 pending files were failures from 16 Carpenters and 17 Vangelis FLACs, all with `fingerprint does not match the source`.
- Reproduction showed the source and transcoded MP3 raw fingerprints differed by 0.22% of bits, not a different recording. The exact encoded-string check was too strict.
- Verification now keeps the exact check fast path, then falls back to raw Chromaprint comparison with a 10% bit-error limit and a 90% length ratio. It also rejects a source whose fingerprint no longer matches the scan.
- The import page now shows the stored error per file and a count of previously failed files, so pending failures are not mistaken for processed files.
- Retested with the real failing `Vangelis - Pour Melia.flac`: it imported successfully and the test copy was cleaned up.
- Retried all 33 pending files with originals kept: 33 imported, 0 duplicate, 0 error, 0 planned. `pending` is now 0, and every original FLAC remains in place.
- Tests: raw comparison tolerance, length and empty guards, transcode similarity, changed-source rejection, and the import error display.

### Import all pending
Status: complete (2026-12-01). 192 tests pass locally and in the dev image.
- The import page only lists the first 200 pending files, so the normal button could not clear a larger backlog in one run.
- When more are pending, the page now offers **Import all N pending**, which creates one job for every pending file. The progress page still tracks the full `processed / total`.
- `all_pending` is handled server-side, so it does not depend on which rows are visible or selected.
- Tests: the button appears only above the 200-file display limit, and a 205-file run processes all 205, not only the visible 200.

### Import cancellation
Status: complete (2026-12-01). 199 tests pass locally and in the dev image.
- The progress page now offers **Stop after current file** while a job is running.
- The request sets `cancel_requested`; the worker checks it before each file, so the current file finishes, the rest stay `pending`, and the job ends as `cancelled`.
- While stopping, the page shows that state and keeps refreshing. Once the worker stops, it returns to `/import?cancelled=1` with a notice.
- Tests: stopping between files, the cancel request, the stopping state, the redirect and notice, and a job that processes one file then cancels.

### Bug fix - import stuck after a server restart
Status: complete (2026-12-01). 207 tests pass locally and in the dev image.
- An import showed `576 of 25883` for over 20 minutes on a 5 MB MP3. The source file was readable, no `ffmpeg` or `fpcalc` process was running, and a 0-byte `.part` file had been created at 17:22:50.
- The dev server logs showed `WatchFiles detected changes ... Reloading` at 17:22:50.894 and `Application shutdown complete` at 17:22:51.012, while the `.part` file appeared at 17:22:50.993. The import thread ran inside the reloaded app process, so it was killed mid-copy and the job stayed `running` forever. The file was not large; the reload was caused by source edits during the import.
- Import jobs now record `current_file` and `current_path` before each file, and `updated_at` as a heartbeat. The progress page shows the current filename and the last five per-file errors from this run.
- On startup, any job still marked `running` is set to `interrupted` with an explanatory error, its partial `.part` files are removed, and unprocessed files stay pending.
- Retried nothing automatically: the two orphaned jobs (576 and 1547 processed) were marked interrupted and their files kept their state. Pending files can be imported again.
- Tests: start/progress ordering, current-file recording, current-file and error display, interrupted page, startup recovery, and `.part` cleanup.

### Bug fix - corrupt embedded cover art
Status: complete (2026-12-01). 200 tests pass locally and in the dev image.
- The last import produced 18 `No JPEG data found` / `mjpeg` errors from two Gerry Rafferty FLAC albums.
- Reproduction showed the FLAC audio was valid, but ffmpeg had auto-selected an embedded picture stream whose JPEG data was corrupt. The error was not warranted for importing the audio.
- The transcode command now maps `0:a:0`, so only the audio stream is used and artwork is ignored. `-map_metadata -1` still strips tags.
- The old command exited 69 on `Baker Street.flac`; the audio-only command exited 0, produced MP3 192 kbps, and matched the source fingerprint within 0.194%.
- Retried all 18 with originals kept: 18 imported, 0 errors. Outputs probe as MP3 192 kbps and stream correctly.
- Added an integration test with a FLAC containing an invalid JPEG picture. It failed before the map change and passes now.

### Bug fix - code review H1: repository files protected
Status: complete (2026-12-02). 211 tests pass locally and in the dev image.
- The code review found that a scan rooted inside an output folder was accepted, and the resulting file could be grouped with its own repository track. A delete, trash or move on the Duplicates page could then remove the repository file.
- `validate_scan_root` now rejects the repo, trash, duplicates and exports folders, and any folder inside them.
- Duplicate collection ignores file copies at a track path and any file under the repository. `resolve_group` passes the repository root, so destructive actions cannot touch a repository file.
- A scanned repository copy no longer appears on `/duplicates`, and resolving its fingerprint returns 404.
- Tests: output subfolder scan rejected, repository copy not grouped, file at a track path not grouped, and the web page plus resolve path leave the repository file intact.

### Bulk duplicate cleanup
Status: complete (2026-12-02). 219 tests pass locally and in the dev image.
- The Duplicates page has a **Process all duplicate groups** form at the top. The action select starts empty and is required; keep, move, trash and delete are offered, with an optional dry run. A browser confirm guards the submit.
- `POST /duplicates/resolve-all` records a `dedupe_runs` job and resolves every current group in a background thread with the chosen action. A second request while a run is active redirects to that run instead of starting another.
- `GET /duplicates/runs/{run_id}` shows the current group and fingerprint, a progress bar over the group total, and a summary of groups, copies, size and errors. The page refreshes every 2 seconds while running and stops when complete.
- Messages are capped at the last 50. Groups resolved before the worker reaches them are counted as skipped; per-copy failures are recorded without aborting the run.
- A startup still marked `running` becomes `interrupted`, with groups already handled left resolved. Indexes are `{ status: 1 }` and `{ started_at: -1 }`.
- Tests cover trashing every group, dry run, unknown action, no groups, the running-job redirect, progress display and startup recovery.
- README and `Docs/Schema.md` document the form, the run lifecycle and the `dedupe_runs` fields.

### Phase 6 - Hardening and documentation
Status: complete (2026-11-30). 190 tests pass locally and in the dev image.
- End-to-end test (`tests/test_end_to_end.py`) drives the web routes with real audio: scan three fixtures, import two and detect the third as a duplicate, resolve the duplicate to trash, create a playlist, add tracks in order, export it, and verify the copied files, `.m3u8` order and library search.
- README covers requirements and required binaries, configuration, setup, dev and prod runs, scanning, importing, duplicates, library, playlists, CSS, maintenance, safety and testing.
- Corrected documentation drift: the UI uses plain forms rather than HTMX, and the data-flow numbering was fixed.
- Hardened playlist track removal. `remove_track` used `modified_count`, which also counted the `updated_at` change, so removing an absent track could randomly report success. It now checks membership before updating, with a regression test that forces a later timestamp.
- Final pass against `AGENT.md`:
  - Catalog: title, artist, album, year, genre, duration and location are stored; any readable folder can be scanned.
  - Duplicates: checked by fingerprint before adding, and resolved by keep, move, trash or delete without removing the repository track.
  - Normalisation: artist folders, `Artist - Title.mp3` names, clean tags, comments cleared, FLAC transcoded to MP3 192 kbps. Existing MP3s are copied without lossy re-encoding, per decision 4.
  - Originals: keep, trash or delete, with a dry run and verification before removal.
  - Playback and playlists: browser player, ordered playlists, and `.m3u8` export with copies.
  - Tests and documentation: 190 tests, schema maintained, phase results recorded here.

## Testing strategy

- `pytest`; `mongomock` for unit tests so no Mongo server is needed.
- Integration tests use real `ffmpeg` and `fpcalc`, generating short sine-wave fixtures at test time.
- An end-to-end test runs scan, import, duplicate resolution and playlist export through the web routes with real audio.
- Every phase must prove success with passing tests before moving on; results recorded in the phase summary.
- Test database name is separate (`music_catalog_test`) when a real Mongo is used.
- `bin/maintenance.sh test` runs the suite inside the dev image; integration tests use the external Mongo and require `ffmpeg`/`fpcalc` in the image.

## Acceptance criteria

- A folder can be scanned and every supported track appears in Mongo with title, artist, album, year, genre, duration and location.
- Imports produce `MP3 192 kbps` files under `<repo>/<Artist>/` with clean tags and `Artist - Title` filenames.
- Duplicate recordings are detected across formats and can be trashed, deleted or moved.
- Originals are only removed after a verified repository copy.
- Tracks can be searched, filtered and played in the browser.
- Playlists can be created and exported as `.m3u8` plus files.

## Risks

- `fpcalc` is a separate install; startup check and README cover it.
- Long scans must not block the web request: scans run in a background thread with progress in `scans`.
- Tag quality varies; the review screen surfaces missing fields rather than guessing.
- The external Mongo must be reachable from the container; `/health` and `start.sh` fail fast with the URI in the error.
- Backups need `mongodump` on the host or the `mongo:8` tools container; remote URIs must be reachable from that container.
