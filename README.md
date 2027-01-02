# rambass-live

Everything it takes to play **Ramba S.S.** live without a drummer: every drum part becomes a
click-locked backing track, with lyric video on the screen and automatic patch changes on the
guitarist's BOSS GX-100. The band is at <https://rambass.com/>.

The band works on the set at **<https://live.rambass.com>**: what each song still needs, and the next
piece done in the browser. That site runs on a small shared server (VPS) and holds the master copy of
every song.

```
  band, in a browser ──► live.rambass.com (VPS) ◄──► Google Drive ──► Reaper
                          songs, sign-in, editors,      a copy of every    fine-tuning,
                          click, beat map, warps,       file, and each     bouncing the
                          Reaper projects               song's project     drum track
                                  ▲
                                  │ asks for work over https
                          a PC running `rambass worker`
                          stems, drum transcription, lyric drafts,
                          drum renders (EZdrummer 3), videos

  deploy.sh / Run workflow ──► tests ──► the VPS builds and restarts

  the gig: Ramba Player on a Windows mini PC, fed from Drive or one downloaded file
```

## Start here

| you want to | read |
|---|---|
| work on the code, run it locally, deploy | **[docs/development.md](docs/development.md)** |
| look after the server | [docs/deploy-live.md](docs/deploy-live.md) |
| let a PC do the heavy work | [docs/worker.md](docs/worker.md) |
| play the gig | [docs/gig-player.md](docs/gig-player.md), [docs/live-runbook.md](docs/live-runbook.md) |

In short:

```powershell
git clone https://github.com/paolodona/rambass-live.git
cd rambass-live
uv sync --frozen --extra server --extra dev --python 3.12
.venv\Scripts\activate                 # macOS and Linux: source .venv/bin/activate
pytest -q
python scripts/dev_live.py             # then http://127.0.0.1:8765/dev/as/admin
```

## Layout

```
src/rambass/            the library and the `rambass` command
  hosted/               the site's server (FastAPI)
  worker.py             the PC's side of the heavy jobs
web/                    the site's pages: plain JavaScript modules, no build step
player/                 Ramba Player (Electron)
songs/<album>/<NN>-<slug>/   one folder per song; song.yaml is what everything is made from
setlists/               running orders
config/                 pedalboard program map, drum maps
reaper/scripts/         ReaScripts: the whole-show project, live transport
scripts/                local site, deploy, backup
docker/, Dockerfile, docker-compose.deploy.yml    the server image
tests/, web/tests/      pytest, node --test
docs/                   see below
```

Song data is not in git: the site holds it, and `rambass pull` brings `songs/` and `setlists/` to a
checkout ([docs/development.md](docs/development.md)).

## How a song fits together

Everything is positioned in **bars**, never seconds: a section, a lyric cue on a new song, a patch
change. One tempo in `song.yaml` turns bars into time, so changing it moves the click, the drum grid,
the Reaper markers and the pedal changes together. (Hand-timed lyric files are the exception:
[docs/lyrics.md](docs/lyrics.md).)

The two albums need different work. *Diversamente Giovani* has finished bases with the drums already
in them, so there is no drum pipeline for it. *Tutti in Fila* is the real work: its drums are
separated from the album mix, written out, corrected on the site and re-voiced.

## The command line

The site and the worker run the same code as the `rambass` command, which also works on a checkout by
itself:

```
rambass status                  # what is left to do
rambass check                   # are the manifests and source files sane
rambass stale                   # is anything on disk out of date?
rambass pull / push             # keep this checkout and the site in step
rambass --help                  # the rest
```

The per-song sequence is in [docs/workflow.md](docs/workflow.md).

## Docs

| | |
|---|---|
| [development.md](docs/development.md) | set up, run locally, test, deploy |
| [hosted.md](docs/hosted.md) | how the site is put together: layout, API, jobs, Drive |
| [deploy-live.md](docs/deploy-live.md) | the server: setup, deploy, logs, backup, restore |
| [worker.md](docs/worker.md) | the heavy jobs on a PC |
| [drive-setup.md](docs/drive-setup.md) | connecting Google Drive |
| [setup.md](docs/setup.md) | dependency tiers, ffmpeg, Reaper, drum plug-ins |
| [workflow.md](docs/workflow.md) | the per-song sequence, and the tempo-drift decision |
| [drums.md](docs/drums.md) | what the transcriber does well and badly |
| [drums-rebuild.md](docs/drums-rebuild.md) | the full process for a professional drum track |
| [transcription-lessons.md](docs/transcription-lessons.md) | what was measured, and what did not work |
| [review-ui.md](docs/review-ui.md) | the local review console |
| [reaper.md](docs/reaper.md) | projects, where bar 1 is, live transport |
| [gx100.md](docs/gx100.md) | GX-100 MIDI, which memories can be selected, tempo sync |
| [lyrics.md](docs/lyrics.md) | the cue format and house style |
| [video.md](docs/video.md) | image cues, rendering, what reads from the back of the room |
| [setlist.md](docs/setlist.md) | how the running order is built and checked |
| [plan.md](docs/plan.md) | the phased plan and its gates |
| [gig-player.md](docs/gig-player.md) | Ramba Player |
| [live-playback.md](docs/live-playback.md) | how the show is driven on stage (the Reaper backup) |
| [live-runbook.md](docs/live-runbook.md) | gig-day checklist |
| [practice-tracks.md](docs/practice-tracks.md) | the side goal: per-member practice tracks |

## Honest limits

* **Drum transcription is a first pass.** It gets the kick, snare and hat backbone and gets toms,
  fills, ghost notes and ride patterns wrong. Budget correction time per song.
* **The GX-100 program map has to be verified against the pedal.** A program change names a slot, not
  a memory, and the pedal decides what that slot means.
* **A correction on the site replaces the drum item the site put in the Reaper project.** Fine-tune on
  a copy, on a track of your own ([docs/reaper.md](docs/reaper.md)).
* **The heavy jobs wait while no worker is running.**

## Deploying

See [docs/DEPLOYING.md](docs/DEPLOYING.md).
