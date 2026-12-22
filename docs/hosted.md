# live.rambass.com: how the hosted site is put together

The one web UI where the band finishes the set. Four people sign in with Google, see
what each song still needs, and do the next piece in the browser, in any order.
This file is the contract between its parts. If the code and this file disagree,
fix whichever is wrong in the same commit.

## Layout

| path | what | may import |
|---|---|---|
| `src/rambass/pieces.py` | the song-state rules: pure, core tier | manifest, reaper, lyrics |
| `src/rambass/hosted/` | FastAPI app (extra `server`) | everything in the core tier |
| `src/rambass/hosted/store.py` | the only code that writes song files on the server | |
| `src/rambass/hosted/drive/` | Google Drive sync, its own models and router | store |
| `web/` | plain JS modules, no build step, served at `/web` | |
| `tests/hosted/`, `web/tests/` | pytest; `node --test` | |

Nothing outside `hosted/` imports `hosted/`. `hosted/` never imports librosa, demucs,
pedalboard or faster-whisper: those are jobs for the worker on Paolo's PC.
Python 3.10 syntax and stdlib (`datetime.timezone.utc`, not `datetime.UTC`).

The repo is PUBLIC. No email address, secret, Drive id, server address or audio in it,
tests included (use `a@example.com`).

## Data directory (`LIVE_DATA_DIR`, `/data` in the container)

```
live.db                     SQLite, WAL, alembic
project/                    a normal rambass project root (pyproject.toml marker,
                            songs/, setlists/, config/): the existing Python runs on it
blobs/ab/<sha256>           earlier versions of files up to 5 MB (yaml, srt, mid, png)
previews/<sha256>.m4a       compressed streaming copies of audio
uploads/<id>/               chunked uploads in progress
secrets/                    Drive refresh token and service-account key, mode 0600
```

`config/` is refreshed from the image at start. `songs/` and `setlists/` are the
master copy and are never overwritten at start.

## Settings: `LIVE_*` environment variables

`ENV, DATA_DIR, WEB_DIR, REPO_CONFIG_DIR, PUBLIC_URL, GOOGLE_CLIENT_ID,
GOOGLE_CLIENT_SECRET, ALLOWED_EMAILS` (comma separated, case-insensitive),
`ADMIN_EMAIL` (may connect Drive and issue CLI tokens), `GIT_REF, HOST, PORT, MAX_CHUNK_MB=50`.
An empty allowlist lets NOBODY in. A person removed from the allowlist loses access on
their next request, not at session expiry.

## Song references

A song is `<album>/<folder>`, e.g. `tutti-in-fila/09-manlio`, in URLs as two segments.
Both are matched against folders that exist; a path is never built from raw input.
File paths inside a song are relative POSIX paths, checked to stay inside the song
folder and restricted to the known subfolders and top-level files.

## Pieces (`rambass/pieces.py`)

Eight pieces: `facts, drums, backing, count_in, lyrics, video, pedal, rehearsed`.

| origin | pieces that apply |
|---|---|
| `extracted`, `programmed` | all eight |
| `backing-track` | all but `drums` |
| `a-cappella` | `video` (a title card) and `rehearsed` |

Excluded songs have no pieces and count nowhere.

```python
pieces_for(song, approvals: dict[str, str]) -> list[Piece]
Piece(key, title, state, check_again, fingerprint, summary, blocked_by, warnings,
      next_action, outputs)      # outputs: [{path, kind, label}], kind audio|video|midi|text|image|data
progress(pieces) -> (approved, total)
```

`approvals` maps piece key to the fingerprint that was approved.

* `missing`: nothing real exists. A template `lyrics.md` or a single default section
  is nothing. `song.status` is NEVER evidence of a file.
* `in_progress`: something exists but is not complete (a lyrics draft, facts without `bars`).
* `needs_listen`: complete, not approved in this version.
* `approved`: the approved fingerprint equals the current one. `rehearsed` has no files:
  it goes from `missing` to `approved` by a click.
* `check_again` (true with state `needs_listen`): approved once, changed since.

A fingerprint is a sha256 over the piece's own manifest fields and output files, plus the
fingerprints of the pieces it rests on: drums on facts; backing on drums; count_in on facts;
lyrics on backing; video on lyrics; pedal on facts; rehearsed on backing, lyrics and pedal.
Only pieces that apply take part. File hashes are cached by (path, size, mtime_ns).

`blocked_by` is only for the impossible (timing lyrics with no audio at all: no base, source
or vocal stem). Everything else is a warning and the person carries on.
`next_action` is one plain English sentence for a musician, never a shell command.

## Clocks

`lyrics.srt` is on the show's audio clock: 0 is the first sample of the region, count-in
included, and the video starts there. The base starts after the count-in, so
`base time = cue time - count_in_seconds`. Everything else is in bars. Screens show Reaper
ruler bars (musical bar + `count_in.bars`); stored values are always musical.

## Store (`hosted/store.py`)

```python
class Store:
    def __init__(self, root: Path, blobs: Path, engine)
    project -> rambass.project.Project
    def songs(self) -> list[Song];  def song(self, album, folder) -> Song     # raises NotFound
    def version(self, ref, path) -> str | None                                 # sha256 or None
    def write(self, ref, path, data: bytes | Path, *, author, base_version, source="site",
              note="") -> FileVersion    # Conflict if base_version is not current; atomic replace
    def edit_song(self, ref, fn: Callable[[Song], None], *, author, base_version, note="") -> FileVersion
    def remove(self, ref, path, *, author, base_version, source="site")
    def history(self, ref, path=None, limit=50) -> list[FileVersion]
    def restore(self, ref, version_id, *, author) -> FileVersion
    def subscribe(self, fn: Callable[[FileVersion], None])   # after commit; Drive sync listens
```

`ref` is `"album/folder"`. `base_version=None` means "must not exist yet". Writes to one song are
serialised by a per-song lock. `FileVersion`: id, ref, path, sha256, size, author, source
(`site|drive|cli|job`), note, created_at, removed. Files over 5 MB are recorded without a blob
(`restorable=False`). `edit_song` runs `save_song`, so a bad edit fails validation and changes nothing.
`ref="_project"` addresses `setlists/*.yaml`.

## API (`/api/v1`, JSON, cookie session, same-origin for writes)

Errors are `{"error": "<code>", "message": "<plain sentence>"}`. A stale write is 409 `conflict` with
`current` (version) and `author`.

| method, path | result |
|---|---|
| GET `/health` | `{ok, git_ref, problems?}` (public) |
| GET `/auth/google/start`, `/auth/google/callback`; POST `/auth/logout` | sign-in |
| GET `/me` | `{email, name, is_admin}` |
| GET `/set` | `{title, order:[SongRow], excluded:[SongRow], totals:{approved,total}, todo:[{ref,piece,title,next_action,skill}]}` |
| GET `/songs/{album}/{folder}` | `SongPage` |
| GET `/songs/{album}/{folder}/file?path=&v=` | the bytes; Range; `v`=sha gives immutable caching |
| GET `/songs/{album}/{folder}/preview?path=` | m4a for an audio file; Range; 202 `{status:"preparing"}` while encoding |
| PATCH `/songs/{album}/{folder}/facts` | `{base_version, bpm?, key?, bars?, count_in_bars?, time_signature?, notes?}` |
| PUT/DELETE `/songs/{album}/{folder}/pieces/{key}/approval` | body `{fingerprint}`; 409 if it moved |
| PUT/DELETE `/songs/{album}/{folder}/pieces/{key}/claim` | who is on it; claims never block anybody |
| POST `/songs/{album}/{folder}/pieces/{key}/comments` | `{text}`; DELETE `/comments/{id}` own only |
| GET `/songs/{album}/{folder}/history`; POST `.../restore` `{version_id}` | |
| GET `/drive`, POST `/drive/connect` ... | drive router, admin only for connect |
| `/cli/*` | bearer token: list files with shas, get, put with `base_version` |

`SongRow`: `{ref, title, album, origin, position, minutes, approved, total, pieces:[{key,state,check_again,claimed_by}]}`.
`SongPage`: `SongRow` plus `{version (of song.yaml), facts:{bpm,key,bars,count_in_bars,time_signature,notes},
sections, prev, next, pieces:[Piece + {approved_by, approved_at, claimed_by, comments:[...], drive:{state}|null}]}`.
`drive.state` is `synced|waiting|failed|off`.

## Extension points

* `hosted/app.py` includes every router in `hosted/routers/__init__.py:ROUTERS`, then the drive router,
  and calls `drive.start(app)` / `drive.stop(app)` in the lifespan.
* `hosted/deps.py` exports `Db, CurrentUser, AdminUser, StoreDep, require_same_origin, ApiError`.
* Models: `hosted/db/models.py` (migration `0001`) and `hosted/drive/models.py` (migration `0002`,
  in the same `versions/` folder).
* `web/app.js` routes `#/`, `#/song/<album>/<folder>`, `#/show`. A card is
  `web/cards/<piece>.js` exporting `render(el, piece, song, ctx)`; `ctx` has `api`, `me`, `refresh()`.

## Google Drive

`Rambass Live/` is made by the app and moved by hand into the band's shared folder; the app finds it by
the id it stored, never by name.

```
Show/  Inbox/  Songs/<Album title>/<nn Title>/{Audio,MIDI,Lyrics,Video,Practice,Reaper}/
```

| song folder | Drive |
|---|---|
| `source/ stems/ render/` | `Audio/` (stems under `Audio/Stems/`) |
| `midi/` | `MIDI/` |
| `lyrics.*` | `Lyrics/` |
| `video/` | `Video/` |
| `practice/` | `Practice/` |
| `reaper/` | `Reaper/` |

`song.yaml`, `provenance.yaml` and `qa/` do not go to Drive: the server is their master.

* Two credentials. Writes: the admin's OAuth token with only `drive.file` (offline), separate from sign-in.
  Reads of what people put there: a service account with Viewer on that one folder. It cannot create files.
* Up: `store.subscribe` queues; same Drive file id, new content. Retry with backoff; state per file.
* Down: poll the service account's changes about once a minute, with a full listing every hour as a safety net.
  Compare md5 to the last synced one, so our own uploads never come back as changes.
* Both sides changed since the last sync: keep both, record a conflict, let a person choose.
* Deleted in Drive: mark missing and offer "put back". Never delete on our side, and never delete or
  overwrite a file the app did not create. `.RPP` files are read, never written.
* No token or key in a log, an error body or the database. They live in `/data/secrets`.
