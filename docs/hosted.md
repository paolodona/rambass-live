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
blobs/ab/<sha256>           earlier versions of files up to 5 MB, and the last two of bigger ones people send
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
(`site|drive|cli|job`), note, created_at, removed. A file over 5 MB is recorded without a
blob (`restorable=False`) while it is in use; when it is replaced or removed under `render/`, `video/` or
`source/` its last two earlier versions stay and can be put back, within the data budget, the one replaced
longest ago going first (`drop_oldest`, called by `Room` when an upload needs the room). `edit_song` runs `save_song`, so a bad edit fails validation and changes nothing.
`ref="_project"` addresses `setlists/*.yaml`.

`write` refuses with `TooBig` a file too big for its kind (`songfiles.size_limit`): yaml 256 KB, lyrics 1 MB, MIDI
and other text 5 MB, pictures and anything else 50 MB, audio and video 2 GB. `song.yaml`, `provenance.yaml` and setlists may not use YAML references
(`&a`, `*a`), and names in `song.yaml` (slug, `source.audio`, `source.backing_track`, `video.lyrics`) have to stay inside the song.

## `/set.json`: the set, for anybody

Not under `/api/v1` and no sign-in (`hosted/set_json.py`): the songs of `setlists/gig.yaml` in order, cut songs
left out, with each one's shift, tunings (semitones from E standard), keys and tempo. It is for comparing with
the practice tool's `/set.json`, which has the same shape (`rambass-set/1`). It names the fields it sends:
never notes, people or files. `slug`s are not the same in the two apps, so compare by title too.

## `/player.json` and `/player/<version>`: the player, for anybody

Also without sign-in (`hosted/player.py`), because the player has none: the newest version, its size and
checksum, and a redirect to the installer. Both come from the releases of the public repository, which
`.github/workflows/player.yml` makes. GitHub's answer is kept for five minutes.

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
| PATCH `/songs/{album}/{folder}/facts` | `{base_version, bpm?, key?, tuning?, recording_key? ("" clears it), recording_tuning? (semitones or "unknown"), bars?, count_in_bars?, time_signature?, notes?, drum_placement? ("" by the beats, or "own")}` |
| PUT/DELETE `/songs/{album}/{folder}/pieces/{key}/approval` | body `{fingerprint}`; 409 if it moved |
| PUT/DELETE `/songs/{album}/{folder}/pieces/{key}/claim` | who is on it; claims never block anybody |
| POST `/songs/{album}/{folder}/pieces/{key}/comments` | `{text}`; DELETE `/comments/{id}` own only |
| GET `/songs/{album}/{folder}/history`; POST `.../restore` `{version_id}` | an earlier `song.yaml` takes the drum notes along and has the drum part made again: the answer then says `remaking: ["drums"]` |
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
`SongPage`: `SongRow` plus `{version (of song.yaml), facts:{bpm,key,tuning,recording_key,recording_tuning,bars,count_in_bars,time_signature,notes,drum_placement},
pitch:({shift}|{pitch_unknown}|{}) + {problem?}, sections, prev, next, pieces:[Piece + {approved_by, approved_at, claimed_by, comments:[...], drive:{state}|null}]}`.
`drive.state` is `synced|waiting|failed|off`.
`SongPage` also has `recording`, where the original recording goes, in the shape of `upload` (null for an a cappella song and one
left out of the set), so it can be sent whatever state the cards are in (`web/lib/recording.js`); and `no_words`, `title_only`.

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

## Bar 1 of a finished base

A backing-track song has no drum work to measure bar 1, so its page offers one: `GET /bar-one` finds
the grid at the song's tempo and the first beat at which anything sounds (`rambass.bar_one`). It is
only a suggestion, drawn and said to be unchecked; `PUT /bar-one` saves what a person settled on as a
one-anchor `practice/align.yaml`. A map with measured beats is never changed this way.

**A bar 1 marked by ear can always be saved** on a song's recording (2026-12-29). Where the beats were
measured, `PUT /bar-one` moves bar 1, keeps the other beats for now and queues `align_fit` with
`{"replace": true}`, which measures them again from it; the warps and the placed drums follow the map.

## Google Drive

`Rambass Live/` is made by the app and moved by hand into the band's shared folder; the app finds it by
the id it stored, never by name.

```
Show/  Inbox/  Songs/<nn Title>/{Audio,MIDI,Lyrics,Video,Practice,Reaper}/
```

`nn` is the song's place in `setlists/gig.yaml`, the number the site shows; a song not in the set has
its title only. The folders are renamed (by id, contents and all) when the running order changes. The
album folders of the earlier layout are binned once empty, which is the only thing the site bins.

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
  overwrite a file the app did not create. (An empty album folder of the app's own is binned, above.)
* `.RPP` files are read, never written, except the app's own one per song (`names.project_path`). When both
  sides changed that one, there is no conflict to settle: the person's version comes down, `reaper_project`
  merges the site's side into it (`rpp.merge`), and the result goes up.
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

`hosted/drive/__init__.py` exports `router`, `start(app)`, `stop(app)` and, for `SongPage`,
`piece_state(session, ref, paths) -> {"state": ...} | None` and
`piece_links(session, ref, piece, paths) -> [{kind: file|folder, name, url}]`, the card's own files in
Drive and the folder it works in (`drive_links` of a piece; empty when Drive is not connected). It reads `app.state.settings`,
`app.state.engine` and `app.state.store`. `drive/fake.py` is the in-memory Drive the tests use.
Setting it up is in `docs/drive-setup.md`; `scripts/drive_probe.py` is the self test without the page.

* A file removed on the site stays in Drive: the site never deletes anything there.
* The app may give the reader its Viewer access itself (POST `/drive/share`), as the folder is its own.
* A site version of a file a person made in Drive goes up beside it as `name (site).ext`.

## Editors and jobs (second round)

### Jobs (`hosted/jobs.py`, `hosted/routers/jobs.py`, migration `0003`)

Until the site has the kit's own sounds (below), the studio-kit recording (`drums_render`) is also
queued by itself: a store listener (`Jobs.on_change`) sees a new best drum MIDI, from any source,
and queues one even while the PC says it cannot do it. A change while one is being recorded queues
one more after it. With the sounds there, the grid plays every change at once, so the whole part is
recorded only when somebody presses the button on the drum card. The card says whether the
recording is current (`pieces.studio_recording`).

**The grid's drum sounds** are the studio kit's own when somebody has recorded them:
`rambass review samples --push` on the PC plays every drum at five strengths through the kit
`review kit` saved (`kitsamples.py`, about a minute) and sends them (`PUT /api/v1/cli/kit/{name}`).
The site keeps them in `<data>/kit/`, serves them only to somebody signed in (`GET /api/v1/kit/…`),
and they are never committed: the plug-in's sounds are licensed, and the repository is public.
With them the page hides the Studio kit switch. Without them it plays the downloaded MuldjordKit
(`docker/build_kit.py`) as before. Run it again after changing the kit.

The drum grid's "Drum volumes" are a listening setting, one per song and the same for everybody
(`web/editors/drums-levels.js`, `PUT /songs/{ref}/drums/levels`, kept in the song's
`qa/drum-levels.yaml`). Each slider sends its own drum only, the last one to move it wins, and a
page shows the others' changes when it is opened or a slider is moved. They touch neither the MIDI
nor the recording, nor `song.yaml`.

```python
enqueue(app, ref, kind, params: dict, author) -> Job     # the same open job is returned, not doubled
register(kind, fn, title=...)                            # a light kind, run on the server
```

`Job`: id, ref, kind, title, where (`server|worker`), state (`waiting|running|done|failed|cancelled`),
progress 0..1, message (a plain sentence), author, created_at, started_at, finished_at.
`fn(run) -> str | None` returns the sentence to show. `run.work("midi/a.mid", ...)` is a `Song` in a
throwaway folder with those files, so the functions of the rest of the package and
`provenance.stamp` work as they are; `run.save(song, "midi/b.mid", ...)` puts the results in the song
and carries their stamps over; `run.progress(0..1, "sentence")`; `run.ref`, `.song`, `.params`,
`.author`, `.store`. `raise JobFailed("A sentence.")` or any `StoreError` is shown as it is.
`register(..., needs=lambda song: "" or "What is missing.", fields=("tempo", ...))`: `fields` are the
parts of `song.yaml` whose change makes a running job start over; without it, all of it.
`hosted/drum_jobs.py` gives `rebuild(run)`, or registers itself on import.
One light job at a time. A job reads files at known versions and writes its outputs through
`Store.write` with `source="job"`; if an input moved while it ran it says so and writes nothing over newer work.

| kind | where | makes |
|---|---|---|
| `drums_rebuild` | server | `midi/drums-restored.mid` (and consolidated) from `song.yaml` |
| `count_in` | server | `render/sticks.wav`, `render/click.wav`. The click is also made again by itself, on a change to the tempo, bars or count-in and at start-up (`{"only": "click"}`), but never one somebody uploaded |
| `title_card` | server | `video/<slug>-card.png` |
| `pedal_midi` | server | `midi/gx100.mid` |
| `align_fit` | server | `practice/align.yaml`: the beats of the recording, from the drum stem and, where the drums are silent, the band's (`beats.fit_song`, as `rambass align --fit`). `{"replace": true}` measures over a map changed by hand. A song with no `bars` is searched to the end of its recording and the map says which bar that is (`bars:`), which covers the song until its length is set |
| `align_warp` | server | `practice/no_drums-aligned.wav` and `practice/drums-aligned.wav`: the band without drums and the original drums, stretched onto the click with one map, one after the other; and `practice/align-check.yaml`, how close the stretched drums land to the part (`align.warp_song`, as `rambass align --warp`) |
| `drums_place` | server | `midi/drums-raw.mid` from `midi/drums-detected.yaml` (what the PC heard, seconds of the recording) through `practice/align.yaml` (`transcribe.place_song`, as `rambass drums place`), for every song that does not say `drums.placement: own`. `{"replace": true}` places over a take changed by hand |
| `reaper_project` | server | `reaper/<slug>.RPP`, with the paths files have in Drive. Queued by itself at start-up (so every song has one), on every change of the song, when somebody saved it in Reaper, and when Drive renames a file. Writes nothing when nothing changed |
| `stems`, `drums_transcribe`, `drums_render`, `lyrics_draft`, `video` | worker | what the matching `rambass` command makes; `drums_transcribe` also sends `midi/drums-detected.yaml` |

**Every song has its drums placed by the map the warp uses, and again when it moves**
(`hosted/place_jobs.py`, 2026-12-24). The transcription puts hits on the grid with a reading of its
own (bar 1, the pulse over 10 s windows, an anchor nudge, a parity check) that sits ~30 ms from the
map, so the new part and the stretched original disagree about where the beats are. Unless song.yaml says
`drums.placement: own`, `drums transcribe` places every hit through
`placement.grid_clock` -- the exact inverse of the warp's clock -- when the map is usable. Every
transcription keeps what it heard as `midi/drums-detected.yaml`, so declaring it later needs no
listening.

*Every song, since 2026-12-24* (Paolo: one rule for every song). On Manlio, the one song with a reviewed
part, placing by the map scored worse against `drums-restored.mid` (restored 3 -> 47), and it was taken
apart: 4 are review edits that lost their hit, and most of the rest is consolidate's vote tipping in two
sections and stamping the tip into every repetition -- the map puts those hits closer to the slots. So
the default is the map, and `own` ("By the transcription's own reading of the beat" in Song facts,
`drum_placement` "own" in the facts PATCH; "" is by the beats) keeps a part reviewed on the old
placement there. Manlio's reviewed part is untouched either way: the site has no
`drums-detected.yaml` for it, so nothing re-places it until it is written out again.

*Why the whole placement moved to the site, not only a staleness flag.* Everything after listening
is pure: the clock is numpy, and `clean_merged_hits` (side-stick hats, cymbal runs, hat pairs,
crash and cross-stem bleed, collisions, playability) takes and returns hit lists with the song's
timeline. Only detection needs librosa. And the map changes on the site by itself (`align_fit`,
whenever a stem is split again or the tempo changes), so a part placed by the map the PC saw would
be off the warp by exactly the difference -- a flag would only say so until Paolo ran a command.
So the PC keeps the listening and the site redoes the placing: for a song placed by the map,
`drums_place` is queued by itself (`jobs.WATCHERS`, after the fit so it places by the new map) when
the map, what was heard or the tempo/bars/count-in/subdivision/placement change, and at start-up --
so taking `placement: own` away places the take straight away. Never over a take changed by hand, nor one
nothing stamped (made before this, or by hand), and new code alone is no reason -- the rule of
`drum_jobs._outdated`. A tempo change then puts the take right instead of leaving it behind
(`take_behind`). `midi/drums-raw.mid` placed by the site rests on what was heard and the map; the
stems are in the stamp of what was heard, which `align_jobs.written_out_from_this_stem` reads too.
Placing what the PC kept gives the very MIDI the PC wrote (heard times are kept to the
microsecond). Without the declaration or a usable map (bar 1 alone, or under one anchor a bar) nothing is placed
on the site and the PC's old placement stands. Measured on the real stems: the unquantised part lands
6.8 / 11.8 ms (median / p90, flux detector) from the stretched original on Manlio and 7.8 / 11.0 on
Tutti In Fila, against 20.8 / 52.5 and 19.9 / 61.0 placed the old way; an independent time-domain
detector reads Manlio 7.2 / 23.0, and the finished part misses 15 ms on both songs: on Manlio that is
the floor for an on-grid part against a warp that keeps the groove, on Tutti In Fila the sixteenths the
drummer plays ahead of an even division of the beat, which the fixed grid removes on purpose. See
docs/transcription-lessons.md.

*Deploy note.* `placement.py` holds the clock and the attack snap, not `align.py`/`beats.py`, which
are the code fingerprint of `align fit` and `align warp`: code added there for the transcription would
refit and re-warp every song on deploy for nothing. This deploy does change `beats.py` (the fitter's
second centre, which moves Manlio's last beats and a few of Tutti In Fila's), so every stamped map is
due a refit once, and a warp follows where the map actually changed. A take placed the old way no
longer counts `align.py`/`placement.py` as its code nor `drums-detected.yaml`/`align.yaml` as inputs
(`Step.input_modules`, `Step.only_when_recorded`): `rambass stale` says "the code that makes it
changed" for those takes once, the site says nothing (it ignores new code), and from then on a new beat
finder or warp does not reach them. A stamp written before `drums/placement` was watched has no hash
for it, and every reader (`stale_report`, `place_jobs.due`, `pieces._moved`, `drum_jobs._outdated`)
reads that as unset through `provenance.fields_moved`, so the deploy marks no song's drums behind.

**The band under the new drums keeps itself current** (`hosted/align_jobs.py`). Paolo, 2026-12-23:
*"How would my bandmates that don't run it locally do this if a song is out of sync and the warp
file is stale?"* Tutti In Fila's warp was made at 12:41 on 2026-12-22, its stems were split again at
12:46, and the band drifted under the new drums until somebody ran a command on the PC. So:

* **Finding the beats is the server's too, and there is one fitter** (`align_fit`, 2026-12-23). It
  used to be the PC's, because only librosa could find a beat, and that map was measurably wrong:
  on Tutti In Fila it had bar 1 and then nothing until bar 9 beat 2 (the drums enter at bar 7), and
  that anchor said 466 ms behind the grid where its neighbours said 390, 361, 355, 349, so the
  warped intro came out ~100 ms early and the rest sat 35-55 ms ahead of the part. `rambass.beats`
  is numpy: the song's fixed tempo and bar 1 are the seed, every beat is looked for near where the
  last beats found put it (so it follows drift), with a confidence; the band's stem stands in where
  the drum stem is silent; and an anchor the smooth path fitted without it cannot explain is
  rejected, not followed. `rambass align --fit` runs the same code. The PC's `align_fit` kind is
  gone, and an open row of it from before is taken over by the site at start-up (`Jobs.start`),
  with its params (`replace` included) as they were asked.
* **The site never guesses bar 1.** No bar 1 in the map, no fit: it is not queued, and asked for
  it fails with "Nobody has measured where bar 1 is in the recording yet" (`beats.NO_BAR_ONE`). The
  page offers `drums_transcribe` instead, which measures bar 1 (`transcribe.detect_anchor`) and
  writes it alone into the map when the part it places sits on beats (`grid_confidence` ratio 1.8)
  -- from the drum stem alone or from part stems, since nothing the site makes is a part stem --
  and that write starts the fit, because the map is one of the files the fit watches. Measured on
  the drum stems alone: 0.364 s on Tutti In Fila (the part-stem run recorded 0.352) and 0.708 s on
  Manlio (0.692). When the transcription ran on the drum stem that is here now (its stamp on
  `midi/drums-raw.mid` says so) and there is still no bar 1, it could not be measured, and running
  it again would give the same answer: the page then offers no button and says that Paolo has to
  find bar 1 by ear (`align_jobs.BAR_ONE_UNHEARD`). A guess at the first strong hit put Tutti In
  Fila's bar 1 at 14.270 s against 0.352 s, 6.73 bars late, in a map that looked healthy.
* Both jobs are queued **by themselves** (`jobs.WATCHERS`) and at start-up (`jobs.AT_START`), which
  is how new code reaches existing songs after a deploy. The fit, when `stems/drums.wav`,
  `stems/no_drums.wav` or the tempo or bars change and the map is missing or behind -- **never over
  a map changed by hand** (`provenance` says "edited"), nor over an unstamped one with more than
  bar 1, nor with no bar 1 at all; bar 1 alone, as the drum transcription writes it, is a
  measurement the fit keeps, and writing it is one more change the fit acts on. It is
  queued before the warp, jobs run in order, and the map it writes is one more change the warp
  acts on. The warp, when the map, a stem or `song.yaml` is written and either warp is behind.
* "Behind" is `review.warp_state`: the warps' **own** provenance (unstamped, the map, the stem, tempo,
  bars, the code), without `rambass stale`'s cascade -- both files, the band and, when there is a
  drum stem, the original drums: missing when either is, else behind when either is. A drum stem
  split again leaves the band's warp current (the map describes the same recording) and puts the
  stretched drums behind, so the drums page does not play the original until the
  site has made them again.
* A band that is behind is **not played**, the same rule as a missing one: it drifts. The drums
  page (`band` in `GET .../drums`: `{state, kind, params, why, lined_up}`) says why and offers the
  job that comes first: `stems` (`only_drums`) with no stems, `drums_transcribe` with no bar 1 (none when it ran on this
  stem and could not measure one),
  `align_fit` with bar 1 alone, else the warp -- worded about the original drums when only their
  warp is behind, since the band then plays fine. `lined_up` is `practice/align-check.yaml` as a
  sentence, shown next to the band switch, and it says over how many of the part's hits, and how
  many were left out: a hit with no onset of the original within 100 ms is not counted ("the new
  part has 1017, so 315 were not measured" on Tutti In Fila, where
  the hits without an onset of their own had picked a neighbour 90-120 ms away under the old map).
* **The gauge** (`beats.line_up`, written by the warp into `practice/align-check.yaml`, tied to the
  fingerprint of the stretched drums it measured): onsets of `practice/drums-aligned.wav` against
  the kick and snare of `Song.best_drum_midi()`, each hit's nearest onset within 100 ms; count,
  median and p90 of the absolute offset, and the signed median (positive: the original lands
  after the part). Measured 2026-12-23 on the server's own stems, against the same MIDI:

  | | librosa map (median / p90 / signed) | numpy map |
  |---|---|---|
  | Tutti In Fila (`drums-quantized.mid`, 702 of 1017 hits) | 39 / 81 / -31 ms | 13 / 57 / -6 ms |
  | Manlio (`drums-restored.mid`, 288 of 320) | 27 / 47 / -27 ms | 10 / 27 / +1 ms |

  A time-domain attack detector that shares nothing with the flux envelope agrees (signed median
  -34 -> -9 ms on Tutti In Fila, -28 -> 0 ms on Manlio), so the gauge is not just agreeing with the
  detector that made the map. What is left on Tutti In Fila is the part's own placement by the old
  transcription method, not the warp.
* Line endings never count as a change (`provenance.same_file`): a map written on Windows is CRLF,
  the store keeps LF, and Tutti In Fila's untouched map read as "edited" on the server.
* Memory, measured: a 6-minute stereo bed is 130 MB of float32; the warp peaks near 325 MB with
  `write_wav` going a block at a time (it used to add 386 MB of whole-file copies). The two warps
  run one after the other and never hold each other's audio: the whole `align_warp` job on Tutti
  In Fila (5:47, both warps and the gauge) peaked at a 355 MB working set for the process. The fit
  decodes each stem mono at 22.05 kHz and keeps only its envelope: 60 MB traced, 111 MB working set
  for the process.

The worker ([worker.md](worker.md)) is `rambass worker` on Paolo's PC: it polls over https with a CLI token (nothing connects
in to the PC), downloads inputs into its own work folder, never into the repo's `songs/`, runs the
existing command there and uploads the result. A worker job is a kind from the table plus checked
parameters: the site can never send it a command line. A job whose worker disappears goes back to waiting.
The worker says which kinds it can do and why not the others; the site does not offer those.

| method, path | |
|---|---|
| POST `/songs/{a}/{f}/jobs` `{kind, params}` | 201 Job; 400 with what is missing |
| GET `/songs/{a}/{f}/jobs` | `{jobs: [newest of each kind], kinds: {kind: {title, where, can, why}}, worker}` |
| GET `/jobs/{id}`, DELETE `/jobs/{id}` | follow, cancel |
| GET `/worker` | `{online, last_seen}` |
| `/cli/worker/*` | bearer only (`finish` can be repeated after a lost answer: what is saved already is not saved twice; `fail` with `closing: true` hands the job back without counting a try): claim, `jobs/{id}/heartbeat`, `jobs/{id}/uploads` and `uploads/*`, `jobs/{id}/finish`, `jobs/{id}/fail` |

In a card: `jobWidget({ref, kind, label, ctx, params, onDone})` from `web/lib/jobs.js`.
A recording to look at and drag things on: `waveform({...})` from `web/lib/waveform.js`.

### Editor routes

Every write takes `base_version` and answers with the new one; 409 as everywhere.

| route | owner file |
|---|---|
| GET `/songs/{a}/{f}/lyrics` | `{version, broken, cues, waiting, words:{version,text}, problems:[{cue,text}], sources:[{path,version,broken,clock,cues}], count_in, timed_on, recording:{pairs,how}, screen, images}` |
| PUT `/songs/{a}/{f}/lyrics` `{base_version, cues:[{start,end,text}], timed_on?:{path,bar1?,count_in?}}` | writes `lyrics.srt` with `rambass.lyrics`; `{version, cues, problems}` |
| POST `/songs/{a}/{f}/lyrics/check` `{cues}`, POST `.../lyrics/import` `{name, text}` | `{problems}`, `{cues}`: nothing is written |
| GET/PUT `/songs/{a}/{f}/words` `{base_version, text}` | `lyrics.txt`, the words before they are all timed: one phrase per line, an empty line is a verse break |
| GET `/songs/{a}/{f}/drums` (grid by section), PUT `.../drums/edits`, notes and section-done routes (see below) | `routers/drums.py` |
| PUT `/songs/{a}/{f}/sections`, PUT `/songs/{a}/{f}/pedal` | `routers/arrangement.py` |
| GET `/show?setlist=`: each song's length, what stops it and what waits for a yes; GET `/show/export?setlist=&click=`: a zip sent as it is read (`hosted/show.py`, `hosted/zipstream.py`) with media, `show.rbs` with paths relative to itself, the ReaScript and two sheets. Never a `.RPP` | `routers/show.py` |
| GET `/songs/{a}/{f}/peaks?path=` `{rate, seconds, peaks}` (base64 int8 low, high pairs), 202 while it is made | `routers/jobs.py` |

Lyric times in the editor (`web/editors/lyrics*.js`) are always on the show clock. `recording.pairs` maps a
recording onto it (`[recording seconds, show seconds]`), and `recording.how` says how far to trust that:
`measured` from `practice/align.yaml`, `saved` when somebody set bar 1 by ear, `guess` otherwise. A bar 1 set by
ear is kept in the note of the `lyrics.srt` version timed with it; a bar 1 marked by ear is never written into `align.yaml`, because
the drum transcription reads it. The `align_fit` job writes that file, keeping bar 1; the transcription reads bar 1, and every anchor when the song declares `drums.placement: map` and the map is good enough to place the hits by (then `drums_place` follows each new map).

`video.no_words: true` in `song.yaml` says nobody sings in the song: lyrics are complete and the video is only its title card
(`title_only`, as for an a cappella song). Timed words win over it. PUT `/songs/{a}/{f}/no-words` `{base_version, no_words}` answers
with the `SongPage`.

`timed_on` is saved also when no line moved: the version stays, and its note gets a new row in the history (`Store.remark`).

`gx100.not_needed: true` in `song.yaml` says the song needs no pedal change; the pedal piece is then complete. Listed changes win over it.

`PUT .../sections` takes `{base_version, sections:[{name, bar, beat, was}]}` and answers with the `SongPage`. `was` is
`{bar, beat}` of the section in the version being edited, null for a new one: that is how its note and how its drums are
played (`backbeat`, `voicing`, `hats`) move along. `PUT .../pedal` takes `{base_version, changes:[{bar, memory, name}],
not_needed}` and answers with the `SongPage`; GET `.../pedal` is `{version, not_needed, changes:[+ problem], sounds:[{memory,
name}], map_problem}`. GET `.../arrangement` is `{recording: {source, anchors:[{bar, beat, at}]} | null, tempo_changes}`, read
from `practice/align.yaml`. Only the `align_fit` job writes that file: bar 1 marked by ear stays in the browser that marked it.
A pedal change can only be at the start of a bar, also where a section starts in the middle of one.

### Drums (`routers/drums.py`, `drum_edits.py`, `drum_jobs.py`, `web/editors/drums*.js`)

| route, under `/songs/{a}/{f}/drums` | |
|---|---|
| GET `` | the part by section, notes, ticks, what can be listened to and why not; `?scratch=true` shows an empty grid for a song that waits for a recording |
| POST `/preview` `{sections}` | the same with other section settings; saves nothing |
| PUT `/edits` `{base_version, edits, sections}` | all or nothing; answers like GET. `edits`: `{kind: missing-hit, extra-hit, swap-hit or velocity, bar, beat, instrument, swap_to?, velocity?}`; `sections`: `{bar, beat, hats?, voicing?, backbeat?}` |
| POST `/notes`, POST `/notes/act` `{key, action, base_version?}` | promote, demote, dismiss, reopen, remove. Only promote and demote change the part, so only they take `base_version` |
| PUT `/done` `{bar, beat, done}` | no `base_version`: two people ticking different sections both count |
| GET `/clip?side=&bar=&beat=&v=&speed=&shift=&whole=` | one section (`whole=1`: the whole song as one, the grid's "All", first section to last) of `ref`, `ref-band`, `cand` or `cand-band` as FLAC, cut on that side's clock: the grid's for all four when the song is warped. `shift` not 0 asks for the gig pitch: only a side taken from the recording moves, by the song's shift (see The pitch of the recording); the stretched drums are drums and never move |

* The grid is computed (`drum_jobs.build`), it is what `drums_rebuild` would write now. The steps and settings are those of
  `drums clean`, `consolidate` and `restore`, held to them byte for byte by `tests/hosted/test_drums_build.py`.
* An edit is a line in `song.yaml`, through `review.promote_notes` and `demote_note`; for an `extracted` song also a promoted
  note. A part written on the site keeps no notes about its own hits.
* A MIDI file changed by hand is never replaced without `{"replace": true}`. Sections are voted on for the first time only
  with `{"even_out": true}`. New code alone does not make a part again.
* An edit changes only the hits it names. A line of `drums.additions` without a loudness takes the middle one of its drum, so
  another edit could move it; the site writes down the loudness it had (`drum_edits.and_nothing_else`).
* `bars: 0` in the answer means the length is not known: the grid then goes on to the last hit there is.
* `take_behind` is true when the tempo changed after `drums-raw.mid` was made. Its hits are where they were played, on bars that
  moved; `drums_transcribe` puts that right, a rebuild does not.
* `not_evened` is a sentence when a part that was evened out has one section left, else "". Voting would make the whole song one
  bar, so the part is built from `drums-quantized.mid`, and `drums-consolidated.mid` stays where it is, unused.
* **One clock when the song is warped** (`review.on_the_grid`: both warps current). `ref` is then a clip of
  `practice/drums-aligned.wav` and `ref-band` of `practice/no_drums-aligned.wav`, cut at the grid times `cand` and
  `cand-band` are cut at (`review.GRID_CLOCK`), so all four start and last the same and switching sides is a mute that
  lands on the same beat. On its own clock the original sat up to 380 ms (Tutti In Fila, verse-1) / 200 ms (Manlio) from
  the same beat of the new part inside one section. A section's `original` says `"clock": "grid"` then.
* **Without a current warp there is no original** (Paolo, 2026-12-29, "no fallback anywhere"): `ref` and
  `ref-band` are unavailable with the reason, and the band under the new part is `practice/no_drums-aligned.wav` when
  its own warp is current, or nothing. The song page's `on_click` `{path, why, kind, params}` names the one sound the
  Sections and Last bar tools, the header player and the lyrics pages may play by themselves.

## The pitch of the recording

How far the recording moves to sound like the gig is one pure function, `rambass.pitch.recording_shift`
(`Song.pitch_shift()`). **Both keys are chord shapes**, never what is heard: `key` at the gig and `recording_key`
on the record, when it differs (sharps and flats both). The tunings say how they sound. With both keys and the
record's tuning known, the shift is the shortest way from `recording_key` moved by `recording_tuning` to `key`
moved by `tuning`, -6..+5 (a tritone goes down). A major key against a minor one is refused in a
sentence: the facts PATCH answers 422. Written into song.yaml by hand it still loads (`Song.advisories()`,
not a manifest problem: it is only for listening and must not stop the drum pipeline); `rambass check` says it,
the song page carries it as `pitch.problem` beside the switch, and the tunings stand in. Otherwise it is
`tuning - recording_tuning`, both counted from standard. Tutti In Fila: Dm a step down sounds Cm, Dm half a step
down on the record sounds C#m, so -1.

What moves is decided in one place, `hosted/pitch.py:recorded`: the recording and what was taken from it
(`source/*`, `practice/*`, `qa/in-context.wav`, `stems/*` but `stems/drums.*` and `stems/parts/*`). The drums never
move: not the stem, not its parts, not `qa/candidate.wav`, not the kit's samples. The backing track is made at the
pitch of the gig. A song page says `pitch` once for the song and marks each such output with `shift`, or
`pitch_unknown: true`. `GET .../preview?path=&shift=` (the server takes the song's own shift, and none for a
file that does not move, whatever number arrives -- `pitch.clip_shift`, as for a drum clip) makes that copy with ffmpeg's `rubberband`, at the same
length; `/drums/clip?shift=` cuts with the same filter (`previews.pitch_filter`), before `atempo`, and only for a
side whose file `recorded` says moves (a whole recording standing in for `ref` does, the drum stem does not), by the
song's own shift whatever number the browser sent. The shift is part of the clip's name. Measured on the bands of
Manlio and Tutti In Fila (8 s clips at 30/95/150 s of `stems/no_drums.wav` and Manlio's
`practice/no_drums-aligned.wav`): same length, and the shifted onsets land late, never measurably early, by
0.5-6 ms (about 2 ms typical) -- the size of the warp's own WSOLA displacement, not a flam. The drum page now plays
its band clips at the gig pitch by default, and a shifted clip costs about 4x a plain one to cut (0.72-0.77 s
against 0.16-0.18 s for 8 s, one at a time), so the first play of each section is that much slower on the small
server; after that it is cached.

The page has **one switch per song**, "Gig pitch" / "Original pitch", at the top of the song and of the drum and
lyrics editors over it (`web/lib/pitch.js`, kept per song in the browser as the draft `${ref}.pitch`, gig by
default). Every player asks it and follows a flick: an `<audio>` player keeps its place and whether it was playing,
the by-ear tools and the drum clips fetch the other copy and carry on from the same moment. The browser only says
gig or original; the server says what moves and how far.

The copies at the gig pitch are made before anybody asks, behind anything somebody waits for: at start-up and
whenever `song.yaml` or a recorded file changes, for a song with a shift (`Previews.warm`). They are guesses:
each is fitted into the room the cache has when its turn comes (the plain copy's size, or the file's length at
160 kbit/s, then measured once made), and one that does not fit is dropped with every guess behind it rather than
trimming for itself, so a guess never pushes out a copy somebody is listening to. Nor later: the cache is trimmed
least recently heard first (sending a copy touches it, `Previews.heard`) and a guess is stored as the oldest copy
there is, so the next real request trims guesses before anything somebody played. A guess somebody asks for, even
while it is being made or measured, becomes an ordinary request. A guess that fails (a full disk, ffmpeg) is not
remembered as a failure: somebody pressing play a moment later is tried for, not told the file may be damaged. Manlio's whole recording takes about 27 s to shift
on a desktop, against 8 s for the plain copy.
