# The worker: heavy jobs on the PC

live.rambass.com is a small server. When somebody presses "Split the recording", "Make the video",
"Write the lyrics from the recording", "Write out the drums" or "Play the drum part", the work waits
until a program on Paolo's PC takes it. The site says so: while the PC is off it says the job waits.

The program asks the site for work over https. Nothing connects in to the PC, no port is opened, and
the site can only ask for the jobs in the table in `src/rambass/worker.py`, with values from fixed
lists. It never sends a command.

## Start it

Once:

1. Sign in this PC, if `rambass push` has never been used here: make a token at
   <https://live.rambass.com/tokens.html> and give it to `rambass remote login`.
2. See what this PC can do:

   ```powershell
   cd C:\Users\<you>\prj\rambass-live
   .venv\Scripts\rambass worker --check
   ```

   It takes half a minute, because it has the drum plug-in play one bar. "no" comes with the reason,
   and the site shows that reason instead of the button.

Then, whenever the PC should work for the band:

```powershell
cd C:\Users\<you>\prj\rambass-live
.venv\Scripts\rambass worker
```

Leave the window open. Ctrl+C stops it; a job it was in the middle of waits for the next start.
`--once` does what is waiting now and stops.

### Start it by itself when you sign in to Windows

In PowerShell, in the repo folder:

```powershell
$repo = (Get-Location).Path
$do = New-ScheduledTaskAction -Execute "$repo\.venv\Scripts\rambass.exe" -Argument "worker" -WorkingDirectory $repo
$when = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$how = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit 0
Register-ScheduledTask -TaskName "Ramba worker" -Action $do -Trigger $when -Settings $how
```

It runs as you, in a window. `Unregister-ScheduledTask -TaskName "Ramba worker"` takes it away.
A PC that is asleep does no work: the job starts when it wakes up.

## What each job needs here

| job | needs | about, for a five minute song |
|---|---|---|
| Split the recording | ffmpeg, `uv pip install -e ".[separate]"` | several minutes on the processor |
| Write out the drums | ffmpeg, `.[audio]`, and the split recording | a few minutes |
| Write the lyrics | ffmpeg, `.[lyrics]`, best with the recording already split | several minutes |
| Play the drum part | `.[vst]` and EZdrummer 3 with a working licence | about a minute |
| Make the video | ffmpeg | a few minutes |

The times are guesses for this kind of PC, not measurements. The first split and the first draft
also download their models.

**Finding the beats is not a job for the PC any more** (2026-12-23). It needed librosa, which is why
it was here; `rambass.beats` does it in numpy, so the site does it itself whenever the drums are
split off and bar 1 is known, and lines up the band and the original drums after it (docs/hosted.md,
Jobs). Bar 1 still comes from here: "Write out the drums" measures it and, when the part it places
sits on beats, writes it into `practice/align.yaml` -- with or without part stems -- and that is
what lets the site find the rest. When it ran on the current drum stem and could not, the site stops
offering it and asks for bar 1 by ear. An old worker that still
offers it is not asked for it, and a job of that kind left waiting from before is taken over by the
site when it starts, with what it was asked. `rambass align <song> --fit` on this PC runs the same
code, and guesses bar 1 only with `--refit-bar-one`.

**EZdrummer without a licence starts normally and plays silence.** So a silent result counts as a
failure, here and at the start-up check. Once the licence works again, start the worker again.

## The lyrics without the PC: the listener on the server

Writing the lyrics is the one heavy job a small server can do. The same program runs there in a
second container that takes only that work. It needs about 3 GB of free memory while it listens and
2 GB of disk for the model, and it gives way to everything else on the server.

1. On the server, look whether there is room: `nproc; free -h; df -h /`. With less than 3 GB under
   "available", leave the lyrics to the PC.
2. Make a token at `/tokens.html` on the site, and add to `~/live-production/.env`:

   ```
   COMPOSE_PROFILES=listen
   RAMBASS_REMOTE_TOKEN=<the token>
   ```
3. Deploy as usual. `docker compose -f docker-compose.deploy.yml logs listener` says "Waiting for
   work".

To turn it off, take the `COMPOSE_PROFILES` line out and run
`docker compose -f docker-compose.deploy.yml stop listener`. With both running, whoever is free
first takes the job. A song whose recording is being split waits, because the words are heard best on
the voice alone.

`rambass worker --only lyrics_draft` does the same on any computer.

## Where it works

In `%LOCALAPPDATA%\rambass-worker` (`--folder` for another place; it refuses a folder inside the
repo). It never reads or writes the repo's `songs/`. The files of the last job stay there until the
next one, and everything its command printed is in `last-job.txt`. The whole folder can be deleted
while the worker is not running.

It uses the code and `config/` of this checkout. After a deploy, `git pull` here and start it again.

## When something goes wrong

* **The connection drops.** It keeps working, waits, and goes on with the download or upload where it
  was. The site gives the job back to the queue after two and a half minutes of silence; when the PC
  comes back first, it carries on.
* **The PC is switched off in the middle.** At the next start it takes the same job again. If the heavy
  part was finished it only sends the result. A job that stops the PC three times is given up.
* **Somebody changes the song meanwhile**, in a part that matters for the job, or saves a newer result:
  nothing is written over it, and the site says so.
* **You close the worker during a job.** The job goes back to the queue, and that does not count as one
  of the three.
* **"... is not a recording that can be read"**: what was uploaded is not sound, whatever its name says.
  ffmpeg is only allowed to open real audio formats here, never a playlist that points to other files.
* **"This did not work on Paolo's computer"** on the site: read `last-job.txt`.
* **"a worker is running already"**: only one can use a folder. Close the other window.
