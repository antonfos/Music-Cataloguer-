# Database Schema

Database: `music_catalog` (MongoDB). All timestamps are UTC `datetime`.

## Collection: `tracks`

One document per song in the repository. Source of truth for the catalog.

| Field | Type | Notes |
|-------|------|-------|
| `_id` | ObjectId | |
| `fingerprint` | string | Chromaprint fingerprint; unique |
| `title` | string | Required |
| `artist` | string | `Unknown Artist` when missing |
| `album` | string | May be empty |
| `year` | int or null | |
| `genre` | string | May be empty |
| `track` | int or null | Track number |
| `duration` | float | Seconds |
| `bitrate` | int | kbps of repository file |
| `format` | string | `mp3` |
| `path` | string | Absolute path in the repository, always under `/music/repo` |
| `size` | int | Bytes |
| `added_at` | datetime | |
| `updated_at` | datetime | |

Indexes:

- `{ fingerprint: 1 }` unique
- `{ artist: 1, album: 1 }`
- `{ title: "text", artist: "text", album: "text" }` (library search)
- `{ path: 1 }` unique

Example:

```json
{
  "_id": "66f1c0...",
  "fingerprint": "AQADtE...",
  "title": "Blue in Green",
  "artist": "Miles Davis",
  "album": "Kind of Blue",
  "year": 1959,
  "genre": "Jazz",
  "track": 3,
  "duration": 337.2,
  "bitrate": 192,
  "format": "mp3",
  "path": "/music/repo/Miles Davis/Miles Davis - Blue in Green.mp3",
  "size": 8103424,
  "added_at": "2026-11-28T12:00:00Z",
  "updated_at": "2026-11-28T12:00:00Z"
}
```

## Collection: `files`

One document per audio file found during a scan. Holds the review and import state.

| Field | Type | Notes |
|-------|------|-------|
| `_id` | ObjectId | |
| `scan_id` | ObjectId | Reference to `scans` |
| `path` | string | Absolute source path; unique. May be outside the configured music root |
| `filename` | string | Original file name |
| `format` | string | `mp3`, `flac` |
| `size` | int | Bytes |
| `duration` | float | Seconds |
| `fingerprint` | string | Chromaprint fingerprint |
| `tags` | object | Raw extracted `title`, `artist`, `album`, `year`, `genre`, `track` |
| `status` | string | `pending`, `imported`, `duplicate`, `skipped`, `error`. `skipped` is set when a duplicate copy is moved or deleted |
| `track_id` | ObjectId or null | Set when imported |
| `duplicate_of` | ObjectId or null | Existing `tracks._id` with same fingerprint |
| `resolution` | string or null | Duplicate decision: `kept`, `moved`, `trashed`, `deleted`, `missing`. Null or absent while unresolved |
| `resolved_at` | datetime or null | When the duplicate decision was applied |
| `error` | string or null | Scan failure (status `error`), or the reason an import failed (status stays `pending` so it can be retried) |
| `created_at` | datetime | |
| `updated_at` | datetime | |

Indexes:

- `{ path: 1 }` unique
- `{ fingerprint: 1 }`
- `{ status: 1 }`
- `{ scan_id: 1 }`

## Collection: `scans`

Progress record for one scan run.

| Field | Type | Notes |
|-------|------|-------|
| `_id` | ObjectId | |
| `root` | string | Folder scanned; any absolute path the app can read |
| `status` | string | `running`, `completed`, `failed` |
| `total` | int | Supported audio files discovered |
| `processed` | int | Supported files handled so far |
| `added` | int | New `files` documents, including error records |
| `skipped` | int | Paths already present in `files` |
| `errors` | int | Files that failed tag or fingerprint reading |
| `unsupported` | int | Files with an extension other than `.mp3` or `.flac` |
| `started_at` | datetime | |
| `finished_at` | datetime or null | |
| `error` | string or null | Reason the scan failed as a whole |

Index: `{ started_at: -1 }`

## Collection: `imports`

Progress record for one import run. It exists so the browser can show per-file progress while the import continues in a background thread.

| Field | Type | Notes |
|-------|------|-------|
| `_id` | ObjectId | |
| `status` | string | `running`, `complete`, `cancelled`, `interrupted`, `error` |
| `file_ids` | array of ObjectId | Selected `files._id` values |
| `original_policy` | string | `keep`, `trash`, `delete` |
| `dry_run` | bool | No files or documents are changed when true |
| `total` | int | Selected files still `pending` when the job started |
| `processed` | int | Results recorded so far |
| `cancel_requested` | bool | Set when the user asks to stop; the worker finishes the current file, then stops |
| `current_file` | string or null | Filename being processed, updated before each file |
| `current_path` | string or null | Source path of the file being processed |
| `results` | array of objects | Per-file `file_id`, `filename`, `status`, `path`, `message` |
| `started_at` | datetime | |
| `updated_at` | datetime | Last worker heartbeat |
| `finished_at` | datetime or null | |
| `error` | string or null | Reason the job failed or was interrupted |

## Collection: `dedupe_runs`

Progress record for one bulk duplicate cleanup. It exists so the browser can show progress and a summary while the cleanup continues in a background thread.

| Field | Type | Notes |
|-------|------|-------|
| `_id` | ObjectId | |
| `status` | string | `running`, `complete`, `interrupted`, `error` |
| `action` | string | `keep`, `move`, `trash`, `delete` |
| `dry_run` | bool | No files or documents are changed when true |
| `total` | int | Duplicate groups when the run started |
| `processed` | int | Groups handled so far |
| `skipped` | int | Groups already resolved before the worker reached them |
| `duplicates` | int | Duplicate copies handled |
| `bytes` | int | Total size of those copies |
| `errors` | int | Per-copy messages recorded |
| `messages` | array of strings | Last 50 messages |
| `current_fingerprint` | string or null | Group being processed |
| `current_label` | string or null | Artist and title of the current group |
| `started_at` | datetime | |
| `updated_at` | datetime | Last worker heartbeat |
| `finished_at` | datetime or null | |
| `error` | string or null | Reason the run failed or was interrupted |

Indexes: `{ status: 1 }`, `{ started_at: -1 }`.

## Collection: `playlists`

Playlist metadata and ordered track references. No audio is stored here.

| Field | Type | Notes |
|-------|------|-------|
| `_id` | ObjectId | |
| `name` | string | Required and unique |
| `track_ids` | array of ObjectId | Ordered; references `tracks._id` |
| `created_at` | datetime | |
| `updated_at` | datetime | |

Indexes: `{ name: 1 }` unique, `{ updated_at: -1 }`. `ensure_indexes` replaces an older non-unique `name_1` index, and refuses when duplicate names already exist.

Example:

```json
{
  "_id": "66f1d2...",
  "name": "Late Night",
  "track_ids": ["66f1c0...", "66f1c1..."],
  "created_at": "2026-11-28T12:10:00Z",
  "updated_at": "2026-11-28T12:10:00Z"
}
```

## Relationships

- `files.track_id` -> `tracks._id` (set on import)
- `files.duplicate_of` -> `tracks._id` (set when the fingerprint already exists)
- `files.scan_id` -> `scans._id`
- `imports.file_ids[]` -> `files._id`
- `playlists.track_ids[]` -> `tracks._id`

Deleting a track is blocked while any playlist references it; the API returns the playlists that do. A successful catalog removal deletes the `tracks` document, clears `files.track_id` and `files.duplicate_of` references, and leaves the audio file on disk.

Playlist export is a filesystem operation, not a collection. It resolves the target under `/music/exports`, copies each available track with a collision-safe filename, and writes `<playlist>.m3u8` with relative filenames in `track_ids` order. Missing files and track IDs that no longer resolve are reported and omitted from the playlist file. No export record is stored in MongoDB.

## Lifecycle

1. Scan creates a `scans` document and `files` documents with status `pending`.
2. Import creates an `imports` job, then creates a `tracks` document only after the output codec, bitrate and fingerprint are verified, and sets `files.status = imported`, `files.track_id` and clears `error`. The exact fingerprint is accepted directly; transcoded audio is compared with a small bit-error tolerance. Before each file, the job records `current_file` and `current_path`; after each file it increments `processed` and stores the result, so the progress page can show the current filename, `processed / total` and any per-file errors. A cancel request is checked before each file: the current file finishes, then the job stops with status `cancelled` and unprocessed files stay `pending`.
3. Import workers run inside the app process. On startup, any job still marked `running` is set to `interrupted` with an explanatory `error`, `current_file` is cleared, the job's partial `.part` files are removed, and its unprocessed files stay `pending` so a later import can retry them.
4. A failed import leaves `files.status = pending` with `error`, so the next import retries it.
5. A file whose fingerprint matches a track is marked `duplicate` with `duplicate_of`.
6. Duplicate resolution keeps the repository track and applies one decision to every extra copy: `kept` leaves the file in place, `moved` moves it to `duplicates/`, `trashed` moves it to `trash/`, `deleted` removes it. The file gets `resolution` and `resolved_at`; moved or deleted copies also get status `skipped`.
7. Bulk duplicate cleanup creates a `dedupe_runs` document and resolves every group with the chosen action in a background thread. It records the current group and aggregate groups, copies, size and errors. On startup a run still marked `running` becomes `interrupted`; groups already handled stay resolved.
8. A duplicate group is derived from `tracks` plus unresolved `files` with the same fingerprint. Files whose path is a track path or lies under the repository are ignored, as are missing source paths, `error` files and resolved files.
9. Unsupported files are counted on the scan; unreadable supported files are stored with status `error` for visibility.
10. Removing a track from the catalog deletes the `tracks` document, clears file references, and keeps the repository file. The removal is refused if any playlist references the track.
11. Playlists reference tracks by ID in array order. Deleting a playlist removes only its `playlists` document. Export copies the available files and writes the `.m3u8`; it never modifies `tracks` or `files`.
12. Sources outside `MUSIC_ROOT` import normally. Their originals or duplicate copies are moved to `<trash|duplicates>/external/<filename>` with collision-safe names, so the music root stays the only place for repository outputs.
