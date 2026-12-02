# Code Review

Date: 2026-12-01
Scope: the whole repository at commit `53434b4` (`app/`, `tests/`, Docker and compose files, `bin/` scripts, docs).

Method: static read of all application code, templates, JS, Docker/compose and scripts. I could not run the test suite or ruff in this environment (`uv`, `pytest`, `ruff`, `ffmpeg` and `fpcalc` are not installed), so no claim below was proven by execution. Each finding cites the code that supports it.

## Status at 2026-12-02

Re-checked against `00c1364`, after the import progress, cancellation and restart-recovery work.

- **H1 fixed:** scan roots inside any output folder are rejected, and duplicate collection ignores file copies at a track path or under `repo/`. Covered at the scan, dedupe and web layers.
- **M2 partly fixed:** imports are marked `interrupted` on startup and partial `.part` files are removed. Scans still stay `running` after a restart.
- **L2 partly fixed:** "Import all pending" removes the repeated-200-files workflow, but the `imports` document still grows with `results` and `file_ids`.
- **L3 partly fixed:** transcoding now uses only the audio stream, so artwork is no longer encoded, but `write_tags` still replaces the whole tag and drops fields.
- **Test gaps:** gap 1 is now closed. Gap 6 is covered for imports but not scans. Gaps 2-5 remain open.
- All other findings remain open as written.

## Summary

The codebase is small, readable and follows the "keep it simple" standard in `AGENT.md`. Module boundaries are clean (`scan` / `library` / `dedupe` / `playlists` / `catalog`), the destructive path in `import_file` is careful (temp file, verify codec, bitrate and fingerprint, then rename, then DB write, then touch the original), and the test suite is broad (about 3,300 lines, unit plus integration plus web).

The main risks are in the data-safety logic around deletion and duplicate detection, not in code quality:

1. A scan rooted inside the repository can lead to repository files being deleted from the Duplicates page.
2. Duplicate detection compares fingerprint strings for exact equality, so it largely misses MP3 vs FLAC duplicates, and it only looks at the first 120 seconds.
3. Concurrent scans or imports are not guarded and can abort jobs or leave orphan files.
4. There is no authentication or CSRF protection on destructive endpoints, and the dev stack publishes the port on all interfaces.

Severity scale: High (data loss or wrong core behaviour), Medium (real bug or risk under plausible use), Low (polish, maintainability).

---

## High

### H1. A scan inside the repository can make the Duplicates page delete repository files

**Status: fixed 2026-12-02.**

`app/scan.py:41-48` `validate_scan_root` rejects a root only if it is exactly one of the output folders. `iter_files` (`scan.py:51-58`) only prunes excluded directories among `dirnames`, never the root itself. Scanning `/music/repo/Artist` (or any subfolder of `repo`, `trash`, `duplicates`, `exports`) is therefore accepted. The folder picker in `routes.py:320-357` allows navigating there, since it only hides the output folders as children.

What happens next:

- The scanned repository file gets a `files` document with the same fingerprint as its own `tracks` document. It is not marked as a duplicate until an import runs, but it is also never importable (the fingerprint already exists), so an import marks it `duplicate`.
- `dedupe._collect` (`dedupe.py:106-140`) returns the track and the file as two copies of the same fingerprint, with the same path. `_group` picks the track as keeper and the file as the "duplicate".
- `resolve_group` with `delete` runs `Path(copy.path).unlink()` (`dedupe.py:236`), which deletes the repository file that the track points to. `trash` and `move` also move the repository file away. The track then points at a missing file.

Suggested fix: in `validate_scan_root`, reject any root that is inside an excluded directory (`folder.is_relative_to(d)`), not just equal to it. Additionally, in `dedupe._collect`, skip file copies whose path equals a track path or lies under the repository. Add a test next to `test_output_folder_cannot_be_scanned`.

### H2. Duplicate detection uses exact string equality, so cross-format duplicates are mostly missed

`import_file` (`library.py:102`) and `dedupe._collect` (`dedupe.py:125-138`) group by `fingerprint` string equality, and `tracks.fingerprint` has a unique index (`db.py:14`). The project itself already found that a FLAC and its MP3 transcode do not produce equal fingerprint strings (commit "Relax import fingerprint check for transcodes", and the tolerance logic in `fingerprint.fingerprints_match`). That tolerance is used only to verify an import against its own source. It is never used to find duplicates.

Consequences:

- A FLAC and an MP3 of the same recording usually land in different groups, so they are both imported. This contradicts the README claim "Detect duplicate recordings across MP3 and FLAC" and the main purpose of the app (reclaiming space).
- Identical MP3 copies are detected, but re-encoded copies at a different bitrate are likely not.

Suggested fix: decide the real contract. Either (a) document that only bit-identical decoded audio is detected, or (b) add a tolerant comparison step (for example compare raw fingerprints with `fingerprints_match` within candidate buckets such as same duration within a second or two, or same normalised artist and title). Option (b) needs an index strategy so it is not O(N^2). Add an integration test that scans a FLAC and its 192 kbps MP3 and expects one duplicate group.

### H3. Fingerprints cover only the first 120 seconds, so different versions can be treated as the same track

`fingerprint.py:16` and `:36` pass `-length 120`. Two files that share an identical first two minutes (radio edit vs extended mix, a live version with the same intro, a truncated or corrupted copy, or a long track with a hidden bonus segment) can produce the same string. With the unique index on `tracks.fingerprint`, the second file is marked `duplicate` and offered for deletion on the Duplicates page, even though it is a different recording.

The import safety check (`library.py:139-143`) has the same blind spot: a transcode truncated after 120 seconds would still verify. Size and duration are never compared.

Suggested fix: store the duration in the fingerprint comparison (require durations to be within about 1-2 s before treating files as duplicates) and verify `probe` duration of the repository copy against the source duration before deleting or trashing the original.

---

## Medium

### M1. No guard against concurrent scan or import jobs; failures leave orphans

- `routes.py:312-318` and `:439-443` start a daemon thread per POST with no check for an already-running job. A double submit starts two scans of the same folder.
  - `scan_folder` does `find_one` then `insert_one` (`scan.py:105-135`). With the unique `files.path` index the second thread hits `DuplicateKeyError`, which is not caught per file, so the scan is marked `failed`.
- Two imports with overlapping file ids both process the same `pending` files because there is no "processing" claim state (`library.py:66-76`).
  - The second `insert_one` into `tracks` (`library.py:151`) raises `DuplicateKeyError` outside any `try`. The whole import job aborts, and the repository file already copied or renamed at that point is orphaned (no track points to it).
- The same unguarded `insert_one` is reached by a scan race that happens between the `find_one` check and the insert (`library.py:102` vs `:151`).

Suggested fix: claim a file atomically (`find_one_and_update({"_id": id, "status": "pending"}, {"$set": {"status": "importing"}})`), and catch `DuplicateKeyError` around the track insert, removing the repository file and marking the source as `duplicate`. For scan, catch `DuplicateKeyError` per file and count it as skipped. Optionally reject starting a scan while another scan with the same root is `running`.

### M2. Jobs stuck in `running` after a restart

Scans and imports run in daemon threads (`routes.py:312`, `:439`). If the container restarts or is stopped mid-job, the `scans` or `imports` document stays `running` forever. The progress pages (`scan_detail.html:3`, `import_progress.html:3`) then reload every 2 seconds indefinitely. A killed import can also leave `*.part` files in the repository.

Suggested fix: in `lifespan`, mark leftover `running` scans and imports as `failed`/`error` ("interrupted by restart"), and optionally delete stale `*.part` files under `repo_dir`.

### M3. No authentication or CSRF protection on destructive endpoints; dev stack listens on all interfaces

- `compose.dev.yml:14` publishes `"${APP_PORT:-8000}:8000"` (all interfaces), while `compose.prod.yml` correctly binds `127.0.0.1`. The dev stack therefore exposes unauthenticated endpoints that can scan any readable path, browse the filesystem (`/scan/browse`), delete originals (`/import` with `original_policy=delete`) and delete duplicates (`/duplicates/resolve`) to the whole LAN. The library is mounted read-write.
- All state-changing routes are plain form POSTs with no CSRF token or `Origin`/`Host` check. A page open in the user's browser can submit a cross-site POST to `http://127.0.0.1:8000/...` (forms are not subject to CORS). The ObjectIds or fingerprints that most destructive routes require make this hard to exploit blindly, but `/scan` needs no id, and DNS rebinding bypasses same-origin protections entirely.

The plan lists remote access and authentication as deferred, which is reasonable for a local tool. The cheap mitigations are still worth doing: bind dev to `127.0.0.1` as prod does, and add a small middleware that rejects non-GET requests whose `Origin` (or `Host`) is not the expected local host.

### M4. Playlist export duplicates files on every re-export

`playlists.export_playlist` copies each track with `unique_destination(target_path, source.name)` (`playlists.py:204`). Exporting the same playlist to the same folder a second time creates `Artist - Title (2).mp3` for every track and rewrites the `.m3u8` to reference the new copies, leaving the first set behind as stale files. There is also no handling for `shutil.copy2` raising `OSError` (disk full, permissions): the request returns a 500 with a partial export and no playlist file.

Suggested fix: clear or overwrite the managed files on re-export (for example copy to the same name if the size matches, or write into a fresh folder), and catch `OSError` per track, reporting it in `missing`.

### M5. Long or non-ASCII names can exceed the filesystem filename limit

`normalise.artist_folder` truncates to 100 characters and `track_filename` to 180 characters, but ext4 and most filesystems limit names to 255 bytes. 100 Cyrillic characters is 200 bytes, but 100 CJK characters is 300 bytes, and a 180-character CJK file name is about 540 bytes. `mkdir` or `copy2` then raises `OSError`, and `import_file` records a permanent failure (`fail()` sets `status="pending"` with the error, so the file is retried and fails forever).

Also: truncation happens after `sanitise_component`, so a truncated name can end in a space or dot (`track_filename` strips only spaces, and `artist_folder` strips nothing), which is invalid on some filesystems. Artist folders are case- and normalisation-sensitive: `ABBA`, `Abba` and a Unicode NFC/NFD variant of the same name become separate folders and break on case-insensitive filesystems.

Suggested fix: truncate by encoded byte length, strip trailing dots and spaces after truncation, and compare artist folders case-insensitively (reuse an existing folder that matches ignoring case and applying NFC).

### M6. "Remove from catalog" leaves an orphan the app can never reclaim

`catalog.delete_track` removes the `tracks` document and detaches `files` documents (`catalog.py:104-113`), but leaves the MP3 in `repo/`. The related `files` document keeps `status="imported"`, so it can never be re-imported. The scanner excludes `repo/`, so the orphan file cannot be rediscovered either (and per H1 scanning it directly is unsafe). The UI says "The file was kept", but there is no path to either delete it or add it back.

Suggested fix: either offer "delete file" on the track page (move to trash), or reset the related `files` document to `pending` so it can be re-imported, and document the behaviour.

### M7. Duplicates page does O(N) work on every request

`dedupe._collect` loads every non-error `files` document and every `tracks` document into memory, then calls `Path(copy.path).is_file()` for every file (`dedupe.py:135`), on every `GET /duplicates` and again after an invalid action (`routes.py:495`). For a library with tens of thousands of files, especially on a network mount, this is slow and holds the request thread. `find_duplicate_groups` also runs the whole pipeline to resolve a single group in `find_duplicate_group` (it filters by fingerprint, which is fine, but still stats files per match).

Suggested fix: use an aggregation grouped by `fingerprint` with `count > 1` in Mongo, then stat only the files in matching groups. Paginate the page.

### M8. Library filter dropdowns load the whole catalog on every page view

`catalog.filter_options` runs four `distinct` queries over the full `tracks` collection per `GET /library`, and the template renders every artist, album, genre and year as `<option>` elements (`library.html:22-58`). With thousands of artists and albums this makes the page heavy and the dropdowns unusable, and the work repeats on every page change and filter submit. Selecting an album also ignores the artist, so albums with common names (for example "Greatest Hits") mix artists.

Suggested fix: cache the options with a short TTL or compute them lazily, or replace album and artist selects with a text filter or autocomplete.

### M9. Search does not use any index; a text index is created and never used

`search_tracks` uses unanchored case-insensitive `$regex` on three fields (`catalog.py:45-50`), which forces a collection scan per search. `db.py:16-19` creates a `track_search` text index that no query uses, which costs write and storage overhead for nothing. The sort `artist, album, track, title` is also not covered by the `(artist, album)` index. This is fine at small scale, and the choice is documented (decision 21, mongomock compatibility), but at least drop the unused text index, or switch the query to `$text` when running against real Mongo.

---

## Low

### L1. Playlist updates are read-modify-write

`playlists.remove_track` and `move_track` read the array, change it in Python and write it back (`playlists.py:131-139`, `:153-167`). Two simultaneous requests can lose an update. `remove_track` can be a single `$pull`. `add_tracks` also issues one `find_one` per track (`playlists.py:110`); one `$in` query is enough.

### L2. `import_files` and the `imports` document grow without bound

`routes._run_import` `$push`es one result per file into the `imports` document, and also stores `file_ids` (`routes.py:159-166`, `:421-437`). A very large import can approach the 16 MB document limit. Import page shows only the first 200 pending files (`routes.py:207`), so a large first import takes repeated rounds (the UI says so, which is acceptable).

### L3. Tag writing drops everything that is not a listed field

`tags.write_tags` replaces the whole ID3 tag (`tags.py:61`). That satisfies "clear comments" but also silently drops cover art, track total (`TRCK` is written without `/total`), disc number, album artist, ReplayGain, lyrics and so on. Consider keeping `APIC`, or at least document the loss in the README. In `transcode_to_mp3`, adding `-vn` avoids encoding embedded cover images as an attached video stream before the tags are replaced anyway.

### L4. Quality policy is first-come, not best-quality

The repository track is always the keeper (decision 20). If a 128 kbps MP3 is imported first and a FLAC of the same recording arrives later, the better copy is the one offered for deletion. Intentional per the plan, but worth a note in the README next to the dedupe feature, or an option to replace.

### L5. `routes.py` repetition and size

`routes.py` is 758 lines and defines every route inside `create_app`.

- The `scan.html` context is built twice with the same eight keys (`routes.py:270-285` and `:293-311`).
- `scan_detail` re-implements `_object_id` (`routes.py:362-366`).
- ObjectId list parsing is duplicated in `run_import` and `add_playlist_tracks`.
- The `duplicates.html` error-path context is built twice.

Extract small helpers (`_scan_page`, `_parse_object_ids`) or split routes into `APIRouter` modules per area. `app = create_app()` at import time (`routes.py:757`) also reads settings on import; fine for uvicorn, but it makes the module hard to import with a different environment.

### L6. Smaller code issues

- `routes.py:70-74` `_object_id` and `routes.py:360-366` both use `raise HTTPException(status_code=404)` inside `except` without `from None`; ruff `B904` would flag these (the repo ignores only `B008`). Check whether `B` rules are enabled; if they are, these fail linting.
- `scan.py:131` catches `Exception` per file, which also hides programming errors (it records them as file errors, which is intended, but log the traceback at debug level).
- `fingerprint.fingerprint` and `raw_fingerprint` duplicate their subprocess and error handling (`fingerprint.py:13-54`); a shared `_run_fpcalc(path, *args)` removes about 20 lines.
- `playlists.py:187` `target_path != exports_root and not ...is_relative_to` is redundant; `is_relative_to` already returns true for equal paths.
- `catalog.utcnow`, `dedupe.utcnow`, `library.utcnow`, `playlists.utcnow` and `scan.utcnow` are five copies of the same function.
- `library.relative_source_path` maps every external source to `external/<name>` (`library.py:40`), so two files with the same name from different folders cannot be told apart in `trash/` or `duplicates/` except by the ` (2)` suffix, and the original folder is lost. Consider keeping a hash or the source directory structure.
- `library.html:98` prints `{{ track.bitrate }} kbps` unconditionally; the other templates guard against a missing value.
- Mongo returns naive datetimes unless the client is created with `tz_aware=True` (`db.py:6`), while the app writes timezone-aware values. Harmless today because templates do not compare them, but easy to trip over.

### L7. Docker and operations

- `Dockerfile` uses `pip install .` and ignores `uv.lock`, so images are not reproducible and can differ from the tested versions. Use `uv sync --frozen` (or export a requirements file from the lock) in the build.
- `.env.example` sets `PUID=1000` and `PGID=1000` uncommented. After `cp .env.example .env`, `bin/start.sh` and `bin/maintenance.sh` source it, so their documented default of "the invoking user's UID/GID" never applies. Users with a different UID will write files as the wrong owner. Comment these out in the example.
- `bin/start.sh:23-27` and `bin/maintenance.sh:16-20` `source` `.env` as shell. A value containing spaces, `$` or `;` is interpreted or breaks. Compose already reads `.env` itself; only the PUID/PGID defaults need exporting.
- `LICENCE` and `LICENSE` are identical duplicates; keep one.
- `Dockerfile` prod stage runs as the compose-provided user but has no `USER` or `HOME`; this works because compose sets `user:`, but `docker run` of the image directly would run as root.

### L8. Frontend

- `player.js` stores the queue and position in `localStorage` and `JSON.parse`s the track queue from the page. This is safe (the queue is built with `tojson`, which escapes `<`, `>` and `&`) and uses `textContent` everywhere, so there is no XSS concern.
- A queue that references a track removed from the catalog fails with a 404 and the player just stops. `ended`/`error` events are not handled, so playback does not advance past an unplayable item. Add an `error` listener that skips to the next track.
---

## Tests

Strengths: broad coverage across all modules, real-binary integration tests marked `integration`, and web tests for each page.

Gaps worth filling (in priority order):

1. Scanning a subfolder of `repo/` and resolving the resulting duplicate (H1).
2. A FLAC and its MP3 transcode landing in one duplicate group (H2).
3. Two concurrent imports and two concurrent scans of the same data (M1). Real MongoDB behaviour (unique-index errors) differs from `mongomock` in places, so one test against a real server would be valuable; everything currently runs on `mongomock`.
4. Non-ASCII long names for artist and title (M5).
5. Re-exporting a playlist twice to the same folder (M4).
6. A restart with `running` jobs present (M2).

## What is done well

- Safe import ordering: temp file, validation, atomic rename, DB write, then original policy, with the original left in place when anything fails (`library.py:125-148`).
- Trash by default, dry-run support in both import and duplicate resolution, and clear per-file error reporting.
- Playlist export is confined under the exports root after `resolve()`, and the m3u8 file name is sanitised (`playlists.py:181-190`).
- Range request parsing is small and correct, with a 416 on malformed ranges and a dedicated unit test module.
- `Settings` is injected through `create_app`, which keeps the web tests free of global state.
- Docs (`PLAN.md`, `Schema.md`, README) record decisions and stay consistent with the code, apart from the cross-format duplicate claim (H2).

## Suggested order of work

1. H1 (scan root inside output folders) and its dedupe guard. Small change, prevents data loss.
2. M1 (atomic claim plus `DuplicateKeyError` handling) and M2 (stale job cleanup).
3. H2 and H3 (duplicate matching contract and duration check). Needs a design decision first.
4. M3 (bind dev to localhost, Origin check).
5. M4, M5, M6 (export, name length, orphaned tracks).
6. Performance items M7 to M9 when the library size makes them visible.

## Updates
