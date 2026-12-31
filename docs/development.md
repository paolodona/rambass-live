# Working on the code

For somebody new to the repository: what you need, how to run it on your own machine, how to check a
change and how it reaches <https://live.rambass.com>.

Read [the README](../README.md) first for what the parts are, and `CLAUDE.md` before changing
anything to do with drums, timing or warping: many questions there are settled by measurement.

## Where things live

| what | master copy | the others |
|---|---|---|
| code | GitHub, branch `main` | the server builds it; your checkout |
| `songs/` and `setlists/` | **the site's data volume on the VPS** | this repo holds what was last brought back with `rambass pull` |
| audio, video, pictures | the VPS, with a copy in Google Drive | never in git |
| sign-in list, Google secrets | `.env` on the server | never in git |

So a `song.yaml` in your checkout may be old. A change to it here does nothing on the site until it is
sent with `rambass push`, and a deploy never touches the songs.

**The repository is public.** No email address, password, token, server address, Drive id or audio in
it, tests included (use `a@example.com`).

## What to ask the maintainer for

Nothing is needed to read the code, run the tests and run the site on your own machine.

| to | you need |
|---|---|
| push | write access to the GitHub repository (accept the invitation). Pushing to `main` effectively controls the server, so two-factor sign-in must be on |
| approve deploys | to be a required reviewer of the `production` environment ([deploy-live.md](deploy-live.md)). No server access needed |
| use the real site | your Google address added to `LIVE_ALLOWED_EMAILS` on the server |
| `rambass pull` and `push`, or run a worker | a token, which only the site's admin can make (`/tokens.html`). It can change the songs on the site |
| deploy by hand, look at logs | an SSH key on the server, and its address |

## Tools

| tool | for | notes |
|---|---|---|
| git | | |
| [uv](https://docs.astral.sh/uv/) | Python and packages | CI and the Docker image use 0.9.22. It fetches Python by itself |
| Python 3.12 | | what CI and the server run. Code must stay valid Python 3.10 |
| Node 20 or newer | the web tests | no `npm install` needed, except in `player/` |
| ffmpeg | anything that reads or makes audio | on Windows see [setup.md](setup.md): winget installs it without putting it on PATH |

Docker is not needed on your machine: the image is built on the server. Reaper, EZdrummer 3 and
Ramba Player are only needed to work on those parts.

## Set up

```powershell
git clone https://github.com/paolodona/rambass-live.git
cd rambass-live
uv sync --frozen --extra server --extra dev --python 3.12
.venv\Scripts\activate          # macOS and Linux: source .venv/bin/activate
rambass doctor
```

`server` is the web app, `dev` is pytest and ruff. That is all the site needs. `rambass doctor` will
say librosa, demucs, whisper and pedalboard are missing: those are the worker's
([below](#the-worker)).

**`uv sync` removes every extra you do not name.** On a machine that also does the heavy work, name
them all each time:

```powershell
uv sync --frozen --extra server --extra dev --extra audio --extra lyrics --extra separate --extra vst
```

The venv has no `pip`. To add one extra without touching the rest: `uv pip install -e ".[audio]"`.

## Run the site on your machine

```powershell
python scripts/dev_live.py
```

Then open <http://127.0.0.1:8765/dev/as/admin> (or `member`, or `stranger` to see a refusal). It is
the real app on a throwaway copy of the songs in your checkout. A page stands in for Google, and
nothing talks to Google, Drive or the real site.

| option | |
|---|---|
| `--port 8765` | another port |
| `--data DIR` | keep the data between runs, in a folder **outside** the repo. What is already there is used as it is |
| `--max-mb 2` | copy audio, video and pictures up to this size |

* Python changes need a restart. Changes under `web/` need only a reload: there is no build step.
* A fresh clone has **no audio**, so the players have nothing to play and `rambass check` reports the
  missing recordings. With a token, `rambass pull --media` fetches them (several GB); then raise
  `--max-mb` so they are copied.
* The drum grid's recorded samples are not in the repo. Without them it plays synthesised ones. For
  the real ones: `python docker/build_kit.py --out web/kit` (a 130 MB download, needs ffmpeg).

For work on the pages alone, on made-up data and without Python:

```powershell
node web/tests/dev-server.mjs
```

## Check a change

```powershell
ruff check .
pytest -q
node --test --test-reporter=dot web/tests/*.test.*js
```

`scripts/deploy-production.ps1 -GateOnly` runs all three, with pytest split in four processes, and is
quicker on Windows. It deploys nothing.

**Write the failing test first.** `CLAUDE.md`, "Testing", says why, and that a number that came from
a measurement gets a test naming the measurement. Tests run without ffmpeg, librosa or demucs; what
needs them is skipped.

## Get the real songs

```powershell
rambass remote login          # asks for the token
rambass pull --dry-run        # what would change here
rambass pull                  # song.yaml, lyrics, MIDI, setlists
rambass pull --media          # audio and video too
```

A file changed on both sides is listed as a conflict and left alone; `--theirs NAME` takes the site's.
Commit what `pull` brought if the repository should have it. `rambass push` sends your changes to the
site, which four people are using: run it with `--dry-run` first.

## The worker

Splitting recordings, writing out drums, listening for words, playing a drum part through EZdrummer
and making videos are too heavy for the server. `rambass worker`, on a PC, asks the site for those
jobs. It needs the extras above, ffmpeg, a token and, for the drum kit, a licensed EZdrummer 3.
[worker.md](worker.md) has the whole of it.

To try a worker against your local site, **do not** run `rambass remote login`: it would replace your
login to the real one. Make a token at `http://127.0.0.1:8765/tokens.html` as the admin and give it to
one shell only, with a folder of its own:

```powershell
$env:RAMBASS_REMOTE_URL = "http://127.0.0.1:8765"
$env:RAMBASS_REMOTE_TOKEN = "<the token>"
rambass worker --folder "$env:TEMP\rambass-dev-worker" --once
```

Do not `pull` or `push` against a local site from a checkout you also use with the real one: what the
two last agreed on is kept in one file, `.rambass/sync.json`.

## Send a change out

Work goes straight on `main`; there are no feature branches or pull requests (`CLAUDE.md`, "Git
workflow"). Two people do this, so pull before you start and again before you push. GitHub refuses a
force push to `main`, and its deletion (the ruleset "main: no force pushes"). Claude Code says at the start of a session whether GitHub has commits you do not
(`scripts/check_remote.py`, which needs `uv`).

```powershell
git pull --rebase       # before starting
git pull --rebase       # again, then run the checks, then:
git push
```

CI tests the site only on `main`, so run the checks before you push.

A push that touches code starts the **Deploy** workflow: it lints, runs every test and then
**waits for one of the two developers to approve it on GitHub** (the run's page, "Review
deployments"; or the mobile app). Approving deploys everything on `main` up to that commit, the
other person's work included. Once approved, the server pulls that commit, builds, restarts, and
the run checks that the site reports it. A push that only touches `*.md`, `docs/`, `songs/`,
`setlists/`, `player/` or `.agent_session/` starts nothing.

Runs nobody approved stay waiting. Cancel the old ones; the server refuses a commit older than the
one it runs anyway.

### Deploy from your machine instead

With SSH access, from a clean, pushed `main`, in PowerShell on Windows:

```powershell
# once: scripts/deploy.local (git-ignored), two lines: host=<host> and user=<user>
scripts/deploy-preflight.ps1      # checks everything, changes nothing
scripts/deploy-production.ps1     # tests, build on the server, restart, wait for the new version
```

`-SkipTests` when the checks have just passed on this very commit. Without `deploy.local` the scripts
ask 1Password for the host and user.

This needs no approval on GitHub. Your push queued a Deploy run all the same, so after a successful
deploy the script cancels the runs for that commit and older ones (with `gh`, if it is signed in). A
run for a newer commit, somebody else's push, stays.

### After a deploy

```powershell
curl https://live.rambass.com/api/v1/health     # git_ref is the version running; problems, if any
```

On the PC that runs the worker: `git pull`, then start the worker again.

Server setup, logs, backups, going back a version and restoring are in
[deploy-live.md](deploy-live.md). Never `down -v`, `volume rm` or `system prune` there: the first two
delete the songs, and the server is shared.

## The player

`player/` is the Electron program that runs the gig on a Windows mini PC ([gig-player.md](gig-player.md)).
It has its own dependencies and its own workflow, which tests it and publishes an installer from
`main`; it is not part of the site's deploy.

```powershell
cd player
npm ci
npm test
npm start
```

## Where to read more

| | |
|---|---|
| [hosted.md](hosted.md) | the contract of the site: layout, API, jobs, Drive |
| [deploy-live.md](deploy-live.md) | the server |
| [worker.md](worker.md) | the heavy jobs on a PC |
| [drive-setup.md](drive-setup.md) | connecting Google Drive |
| [setup.md](setup.md) | dependency tiers, ffmpeg, Reaper, drum plug-ins |
