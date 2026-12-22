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

The repo is PUBLIC. No email address, secret, server address or audio in it, tests included (use
`a@example.com`), and no Drive id in the site's code, tests or docs. Files under `songs/` have
carried links to files in Drive since before the site, and the git history keeps them: what protects
those files is that they are not shared by link.

## Data directory (`LIVE_DATA_DIR`, `/data` in the container)

```
live.db                     SQLite, WAL, alembic
project/                    a normal rambass project root (pyproject.toml marker,
                            songs/, setlists/, config/): the existing Python runs on it
blobs/ab/<sha256>           earlier versions of files up to 5 MB (yaml, srt, mid, png)
previews/<sha256>.m4a       compressed streaming copies of audio
uploads/<id>/               chunked uploads in progress
secrets/                    Drive refresh token and service-account key, mode 0600
before-restore-<time>/      what a restored backup replaced (`hosted/restore.py`)
```

`config/` is refreshed from the image at start. `songs/` and `setlists/` are the
master copy and are never overwritten at start.

## Settings: `LIVE_*` environment variables

`ENV, DATA_DIR, WEB_DIR, REPO_CONFIG_DIR, PUBLIC_URL, GOOGLE_CLIENT_ID,
GOOGLE_CLIENT_SECRET, ALLOWED_EMAILS` (comma separated, case-insensitive),
`ADMIN_EMAIL` (may connect Drive and issue CLI tokens), `GIT_REF, HOST, PORT, MAX_CHUNK_MB=50`,
`MAX_DATA_GB=40` (the site's share of the disk; uploads, Drive copies and previews stop at it or before the disk is full).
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
| `extracted`, `programmed`, `recorded` | all eight |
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
* `approved`: complete, and the approved fingerprint equals the current one. Approving a `missing` or
  `in_progress` piece has no effect, so the site only offers it on `needs_listen`. The exception is
  `rehearsed`, which has no files: it goes from `missing` to `approved` by a click.
* `check_again` (true with state `needs_listen`): approved once, changed since.

A fingerprint is a sha256 over the piece's own manifest fields and output files, plus the
fingerprints of the pieces it rests on: drums on facts; backing on drums; count_in on facts;
lyrics on backing; video on lyrics; pedal on facts; rehearsed on backing, lyrics and pedal.
Only pieces that apply take part. File hashes are cached by (path, size, mtime_ns).

`blocked_by` is only for the impossible (timing lyrics with no audio at all: no base, source
or vocal stem). Everything else is a warning and the person carries on.
`blocked_by` and `warnings` are lists of plain sentences, empty when there is nothing to say.
`next_action` is one plain English sentence for a musician, never a shell command; it is
empty once approved.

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

`write` refuses with `TooBig` a file too big for its kind (`songfiles.size_limit`): yaml 256 KB, lyrics 1 MB, MIDI
and other text 5 MB, pictures and anything else 50 MB, audio and video 2 GB. `song.yaml`, `provenance.yaml` and setlists may not use YAML references
(`&a`, `*a`), and names in `song.yaml` (slug, `source.audio`, `source.backing_track`, `video.lyrics`) have to stay inside the song.

## API (`/api/v1`, JSON, cookie session, same-origin for writes)

Errors are `{"error": "<code>", "message": "<plain sentence>"}`. A stale write is 409 `conflict` with
`current` (version) and `author`. A body over 256 KB is 413 `too_big` before anything reads it (`hosted/limits.py`), except on
the `PUT` routes that take a file.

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
| POST `/songs/{album}/{folder}/uploads` | `{path, size, base_version, note?}` -> `{id, path, size, chunk_size, received:[0,2]}` |
| GET / DELETE `/uploads/{id}` | the same shape, to resume; or give it up |
| PUT `/uploads/{id}/chunks/{n}` | raw bytes, `application/octet-stream`, `n` from 0, every chunk `chunk_size` but the last |
| POST `/uploads/{id}/finish` | `{sha256, base_version?}` -> `FileVersion`; 409 keeps the upload, so it can be finished again |
| (uploads) | 413 `too_big` for its kind; 507 `disk_full`; 429 `too_many` over 5 open ones a person. The same path again replaces the first try |
| GET/POST `/tokens`, DELETE `/tokens/{id}` | admin: the tokens the PC uses. POST `{label}` -> `{id, label, token}`, shown once. `/tokens.html` is a page for it that the server draws |
| `/cli/*` | bearer token: `GET /cli/me`, `GET /cli/files`, `GET`/`PUT /cli/file?ref=&path=&base_version=`, `POST /cli/uploads` (with `ref`), then `/cli/uploads/{id}/...` as above |

`/` sends a signed-out browser to `/signin.html`, which gets `?error=not_allowed|expired|failed` when a sign-in did not work; with no
Google client set the server draws a "not set up yet" page there. A 401 from the API is `signed_out`: the page goes to `/signin.html`.
Each of a piece's `outputs` also has `sha256`, for `v=`. `upload` on a piece is where a finished file for it goes,
`{what, path, accept:[".wav"], base_version}`, or null when a file is not what it needs (`page.py:upload_place`): the card draws the
upload button from it, and a `path` without an ending takes the chosen file's. The drums of an `extracted` song never have one: they are
corrected in `song.yaml`. `claimed_by`, `approved_by` and `author` in a page are
display names. A comment is `{id, piece, text, author, mine, created_at}`. `base_version` for a file
that is not there yet is `null` (left out in a query string). A 202 from `/preview` is not an error: ask again after 2 s.
In `/set`, `todo[].title` is the song's title and `todo[].piece_title` the piece's; songs that are
not in `setlists/gig.yaml` come last in `order` with `position: null`.
`skill` is one of `listen, facts, drums, mix, words, video, pedal, band`.

`SongRow`: `{ref, title, album, origin, position, minutes, approved, total, pieces:[{key,state,check_again,claimed_by}], problem}`.
`problem` is null, or a sentence for a song the site cannot read; its `pieces` are empty then.
`SongPage`: `SongRow` plus `{version (of song.yaml), facts:{bpm,key,bars,count_in_bars,time_signature,notes},
sections, prev, next, pieces:[Piece + {approved_by, approved_at, claimed_by, comments:[...], drive:{state}|null}]}`.
`drive.state` is `synced|waiting|failed|off`.

## Running it on this machine

`scripts/dev_live.py` serves the real app on 127.0.0.1 with a copy of this checkout's songs and a page that stands in for
Google (`/dev/as/admin|member|stranger` signs in at once). The way in exists only in that file, which is not in the image.
`node web/tests/dev-server.mjs` serves the pages alone, on made-up data.

## Extension points

* `hosted/app.py` includes every router in `hosted/routers/__init__.py:ROUTERS`, then the drive router,
  and calls `drive.start(app)` / `drive.stop(app)` in the lifespan.
* `app.state` has `settings, engine, store, previews, uploads`.
* `hosted/deps.py` exports `Db, CurrentUser, AdminUser, StoreDep, require_same_origin, ApiError`.
* Models: `hosted/db/models.py` (migration `0001`) and `hosted/drive/models.py` (migration `0002`,
  in the same `versions/` folder).
* `web/app.js` routes `#/`, `#/song/<album>/<folder>`, `#/show`. A card is
  `web/cards/<piece>.js` exporting `render(el, piece, song, ctx)`; `ctx` has `api`, `me`, `refresh()`,
  `drafts`, `approve(piece)`, `claim(piece, bool)`. A card may also export `action(piece, song, ctx)`, its one
  obvious button (`{label, run(el)}` or null); see `web/cards/README.md`. Also `#/drive`.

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

### Drive API

Anyone signed in may look, check now, and settle a file. Connecting, keys and the self test are the admin's.

| method, path | result |
|---|---|
| GET `/drive` | `DriveStatus`; always 200, also when Drive is off or broken |
| POST `/drive/connect` | `{url}`: send the browser there. Google returns to `/api/v1/drive/oauth/callback`, which redirects to `/?drive=<result>#/`: `connected`, `access_denied`, `expired`, `no_scope`, `no_refresh`, `wrong_account`, `api_off`, `google`, `admin_only` |
| POST `/drive/disconnect` | forgets the token; nothing in Drive changes |
| PUT / DELETE `/drive/service-account` | `{key: "<the JSON file's text>"}` -> `{reader_email}` |
| POST `/drive/share` | gives the reader (service account) Viewer on `Rambass Live/` |
| POST `/drive/check` | 202, look at Drive now |
| POST `/drive/selftest` | `{phase: "start"\|"check"\|"clean"}` -> `{ok, steps:[{key,title,ok,detail}], todo:[sentence]}` |
| POST `/drive/files/{id}/resolve` | `{action}`, one of the `actions` of that entry in `attention`; 202 |
| GET `/drive/inbox` | `{files:[{id,name,size,modified_at,author,state,ref,message}]}`, state `new\|copying\|done\|failed` |
| POST `/drive/inbox/{id}/assign` | `{ref, folder: source\|stems\|midi\|render\|video\|practice\|reaper\|lyrics, replace?}`; 202, or 409 `exists` |

`DriveStatus`: `{state: off|setup|ok|working|problem, headline, detail, is_admin, folder_url, last_checked_at,
counts:{synced,waiting,failed,conflict,missing}, steps:[{key,title,done,help}], problems:[{code,message}],
attention:[{id,kind,ref,path,name,message,actions:[{action,label}]}], skipped:[{name,where,message}], inbox_count,
account, reader_email, free_bytes}` (the last three are null for anybody but the admin).

`hosted/drive/__init__.py` exports `router`, `start(app)`, `stop(app)` and
`piece_state(session, ref, paths) -> {"state": ...} | None` for `SongPage`. It reads `app.state.settings`,
`app.state.engine` and `app.state.store`. `drive/fake.py` is the in-memory Drive the tests use.
Setting it up is in `docs/drive-setup.md`; `scripts/drive_probe.py` is the self test without the page.

* A file removed on the site stays in Drive: the site never deletes anything there.
* The app may give the reader its Viewer access itself (POST `/drive/share`), as the folder is its own.
* A site version of a file a person made in Drive goes up beside it as `name (site).ext`.

## Editors and jobs (second round)

### Jobs (`hosted/jobs.py`, `hosted/routers/jobs.py`, migration `0003`)

```python
enqueue(app, ref, kind, params: dict, author) -> Job     # the same open job is returned, not doubled
register(kind, fn, title=...)                            # a light kind, run on the server
```

`Job`: id, ref, kind, title, where (`server|worker`), state (`waiting|running|done|failed|cancelled`),
progress 0..1, message (a plain sentence), author, created_at, started_at, finished_at.
One light job at a time. A job reads files at known versions and writes its outputs through
`Store.write` with `source="job"`; if an input moved while it ran it says so and writes nothing over newer work.

| kind | where | makes |
|---|---|---|
| `drums_rebuild` | server | `midi/drums-restored.mid` (and consolidated) from `song.yaml` |
| `count_in` | server | `render/sticks.wav`, `render/click.wav` |
| `title_card` | server | `video/<slug>-card.png` |
| `pedal_midi` | server | `midi/gx100.mid` |
| `stems`, `drums_transcribe`, `drums_render`, `lyrics_draft`, `video` | worker | what the matching `rambass` command makes |

The worker is `rambass worker` on Paolo's PC: it polls over https with a CLI token (nothing connects
in to the PC), downloads inputs into its own work folder, never into the repo's `songs/`, runs the
existing command there and uploads the result. A worker job is a kind from the table plus checked
parameters: the site can never send it a command line. A job whose worker disappears goes back to waiting.

| method, path | |
|---|---|
| POST `/songs/{a}/{f}/jobs` `{kind, params}` | 201 Job; 400 with what is missing |
| GET `/songs/{a}/{f}/jobs`, GET `/jobs/{id}`, DELETE `/jobs/{id}` | list, follow, cancel |
| GET `/worker` | `{online, last_seen}` |
| `/cli/worker/*` | bearer only: claim, heartbeat, finish, fail |

### Editor routes

Every write takes `base_version` and answers with the new one; 409 as everywhere.

| route | owner file |
|---|---|
| GET/PUT `/songs/{a}/{f}/lyrics` `{base_version, cues:[{start,end,text}]}`, POST `.../lyrics/import` | `routers/lyrics.py` |
| GET/PUT `/songs/{a}/{f}/words` (plain `lyrics.txt`, the words before they are timed) | `routers/lyrics.py` |
| GET `/songs/{a}/{f}/drums` (grid by section), PUT `.../drums/edits`, notes and section-done routes | `routers/drums.py` |
| PUT `/songs/{a}/{f}/sections`, PUT `/songs/{a}/{f}/pedal` | `routers/arrangement.py` |
| GET `/show`, GET `/show/export` | `routers/show.py` |
| GET `/songs/{a}/{f}/peaks?path=` waveform peaks for an audio file | `routers/jobs.py` |

`gx100.not_needed: true` in `song.yaml` says the song needs no pedal change; the pedal piece is then complete.
