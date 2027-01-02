# Notes for Claude working in this repo

## What this is

Two albums by **Ramba S.S.** turned into a live show: the drummer cannot play
the gig, so every drum part becomes a click-locked, quantised backing track,
with lyric/image video and automatic BOSS GX-100 patch changes. The DAW is
Reaper. Read `README.md` first, and `docs/development.md` for how to set up,
run, test and deploy.

The band's own site is **<https://rambass.com/>** — Italian, sections
`Musica / Foto / Band / Storia / Video / Contatti`. Useful for band photos
(`Foto`) when a song wants an image behind its lyrics or a title card, for the
discography, and for the live footage on their YouTube channel. What it does
**not** have: lyrics pages, a press kit or any download section — so it is not a
source for the missing Tutti in Fila words, which still have to be transcribed by
ear. Anything taken from it belongs in `video/assets/` (gitignored) with the
source noted in the song's `notes:`.

## Where it runs

**Mainly on the VPS.** <https://live.rambass.com> (`src/rambass/hosted/` +
`web/`) is where the band finishes the set, and it is what a change usually has
to work in. Before changing anything, know which of these it runs on:

* **The server** (one container, 768 MB, core tier + the `server` extra +
  ffmpeg): sign-in, editors, the light jobs (click, drum part, beat fit, warps,
  placing, Reaper project, title card, pedal MIDI) and Drive sync. **It never
  imports librosa, demucs, pedalboard or faster-whisper.**
* **A PC running `rambass worker`** (Paolo's): stems, drum transcription, lyric
  drafts, drum renders through EZdrummer 3, videos. It polls the site; nothing
  connects in.
* **The CLI on a checkout**: the same code, by hand. `rambass review` is the
  older local console; the band uses the site.
* **Ramba Player** (`player/`): the gig itself, on a Windows mini PC.

**The server is the master of `songs/` and `setlists/`, and git does not track them** (the template,
READMEs and album notes aside). What is in a checkout is what `rambass pull` last brought, and may be
old: do not read it as the current state of a song, and an edit here reaches the site only through
`rambass push`. A deploy never touches the songs. `scripts/backup_songs.py` zips the site's text
files to Drive (`Rambass Backup`), daily on Paolo's PC. A checkout that still had the songs in git
loses them on the pull that removed them, and `rambass pull` does not bring back a file it synced
before: delete `.rambass/sync.json` first.

**A song's Reaper project reaches Reaper through Drive**, written by the site
and merged, never rebuilt (see "One Reaper project per song" below).

A push to `main` deploys nothing: see [docs/DEPLOYING.md](docs/DEPLOYING.md). `docs/deploy-live.md` has the server; its address and every
secret stay out of this repository, **which is public**.

## The one invariant

**Positions are in bars, never seconds.** Sections, lyric cues, patch changes,
tempo changes — all anchored to bars, converted once in `src/rambass/timeline.py`
from the tempo in `song.yaml`. If you add a feature that stores a time in
seconds in a manifest, you have broken the ability to change a song's tempo, and
that will not show up until someone changes one.

**The one deliberate exception is lyric cues.** They live in `lyrics.srt`, in
seconds, because the band's existing hand-timed files are 100+ millisecond-timed
phrase cues per song authored against a specific master — a performance
transcription, not a musical anchor. See `docs/lyrics.md`. Do not "fix" this by
moving them onto bars; `lyrics.shift`/`scale` exist for when the timing base
moves. Bar-anchored `lyrics.md` still exists for songs written from scratch, and
`lyrics.from_bar_cues`/`to_bar_cues` bridge the two.

The **second** such exception is `practice/align.yaml`, which maps bars (and
beats) to seconds *in the original album recording* so a reference can be
time-warped onto the fixed grid. Same justification as `lyrics.srt` — the seconds
describe an immutable audio file, not a position in the musical grid. It is built
(`align.py`, `rambass align --fit --warp`) and it stores **only the source side**;
the target side is computed from `Timeline` at build time, or a BPM edit silently
stops re-warping. Three things there were measured and are settled: a single
offset is not enough (Manlio drifts −88..+258 ms), anchoring every *beat* beats
every bar (p90 38 ms against 58 ms and 107 ms), and the residual has to be
leave-one-out or a per-beat fit reports a meaningless 0 ms. A fourth is settled
now too: **the warp preserves pitch and must never resample.** `warp_samples`
originally read the source at `position * rate`, which moves rate and pitch
together by `12*log2(rate)` semitones — over Manlio's 308 per-beat segments
(rates 0.929–1.091) that is 2.78 semitones peak to peak wobbling once per beat,
which made the file unusable for the one job it has. It is WSOLA in numpy now,
and the trade is measured: the bass fundamental sits 1.2 cents off the source at
the median (37.2 before), and the warped backbeats land at p90 34.7 ms against
30.4 ms, because WSOLA can displace a transient by up to its 10 ms search
window. Do not "simplify" it back to interpolation, and do not reach for a phase
vocoder (smears the transients that are the whole signal here) or ffmpeg
`atempo` (one fixed rate per instance, so 308 invocations, and it drags the
render out of the pure-numpy tier). Checked on a second song of the album, as
the rule below requires: Tutti in Fila stretches three times as hard (rates
0.808-1.213, 7.02 semitones of swing if resampled) and lands 0.3 cents / p90
2.3 cents off the source with backbeats at p90 23.0 ms against 19.1.

The **fourth** seconds file is `lyrics-heard.yaml`: every word with the times it is sung, in seconds
of the recording, same reason as the other two (they name moments of an immutable recording). It is
what lets the lyrics editor split a line where the second half is really sung; everything works
without it. `lyrics.srt` (short phrases, for the wall, so a joke is not read before it is sung) is the
one people correct, and `lyrics.teleprompter.srt` is **made from it** by the site (`lyrics_jobs.py`)
in the longer lines a singer reads. Line starts somebody chose are kept by matching words, never by
time. Nothing but a person ever writes over a `lyrics.srt` that exists.

A fifth is settled: **the warp path is smoothed, and a finer one is the wrong
instinct.** Drawn straight through every anchor the path is continuous but its
*rate* steps at every knot — 310 knots on Manlio, mean 2.7% and max 14.0% per
beat — which is what Paolo heard as "jarring, speeds up and down in an
unnatural way". Those steps are not tempo: the beat-to-beat rate series has a
lag-1 autocorrelation of **+0.03**, i.e. white noise, where real drift is
autocorrelated. It is tracking per-anchor noise, sd 18 ms. So subdividing to
16ths makes it worse, and `--every-beats` is not the knob. `smooth_anchors`
fits a penalised least-squares spline (`sum (s-at)² + lam*∫(s'')²`, `lam`
default 1.0) so every anchor votes and none dictates; penalising the *second*
derivative means a constant lag and a steady accelerando are free, because a
drummer behind the beat is **translated, not slow**. It is also measurably more
accurate: against simulated ground truth, interpolation is p90 27.7 ms out and
the smoothed path 14.5 ms — the residual against the anchors is rejected noise,
so do not tune `lam` by `residual_holdout_ms`. Two invariants: **bar 1 is
pinned exactly** (it is the hand-measured anchor, `AlignMap.offset` depends on
it, and unpinned it cut the downbeat off the front of the render), and **the
groove is preserved** (a 60 ms late backbeat keeps 61 ms of that, where
interpolation dragged it to 0.7 ms of the grid — flattening the band and then
asking whether the new drums sit where it played is a question with no content
left in it). `--lam 0` restores the old behaviour.
See `docs/practice-tracks.md`.

A sixth is settled: **the beats are found in numpy (`beats.py`), by one fitter,
and an anchor the smooth path cannot explain is rejected, not followed.**
librosa's beat tracker on the PC made the old maps, and on Tutti In Fila it had
bar 1 and then nothing until bar 9 beat 2 (drums enter at bar 7), where one
anchor said 466 ms behind the grid against neighbours of 390, 361, 355, 349; the
path bent to it and the warped intro came out ~100 ms early, the rest 35-55 ms
ahead of the part. The fitter seeds with the song's fixed tempo and bar 1 (kept
exactly), looks for each beat within ±0.2 beat of where the **median offset of
the last 8 beats found** puts it (no fitted rate: a slope across a silent stretch
walked the first version a whole beat off), uses the **band stem's envelope where
the drum stem is silent** (so intros get beats), and rejects the worst anchor at
a time by its **leave-one-out** distance from the smoothed path (`r / (1 - H_ii)`;
the plain residual never caught that anchor, because next to a gap the path bends
to it: 35 ms through it, 78 ms without it), 3.5 robust sd with a 30 ms floor. Its
beats are ~28 ms earlier than librosa's on both songs, and the gauge below moved
accordingly: stretched original drums against the part's kick and snare, median
/ p90 / signed 39/81/-31 -> 13/57/-6 ms on Tutti In Fila and 27/47/-27 ->
10/27/+1 ms on Manlio, confirmed by a time-domain attack detector that shares
nothing with the flux envelope. Do not bring librosa back into the fit, and do
not give the tracker a fitted rate.

The fitter has a **second centre**, and it is not a rate. Manlio's last two bars
rallentando into the stop (offsets .70, .76, .77, .80, .84 s a beat apart) under
a sextuplet fill, and the median of the last eight offsets lags that by several
beats of slowing; the search, favouring its centre, then took the quieter note
one sextuplet *before* each beat -- 77.4 at 307.640 instead of 307.795, 78.1 at
308.656 instead of 308.837, 78.2 at 309.647 (a fill kick) instead of the final
accented snare at 309.823, which the map then placed on 78.2.333. So a peak is
favoured by the nearest of two centres: the median prediction, and the offset
of the beat **right before**, when it was found (never across a gap -- that
would be the extrapolation the median exists to avoid). Measured on both songs
(map-placed part, quantised, against the stem's kick+snare through each map,
median / p90): Manlio 6.7/22.2 -> 6.4/19.6 ms with the flux detector and
8.3/28.1 -> 8.1/25.7 with a time-domain one; Tutti In Fila 7.1/23.0 -> 6.8/22.3
and 9.4/26.3 -> 9.2/25.6. Five anchors move on Manlio, seven on Tutti In Fila
(which gains five). The `MEMORY` knob is **not** the fix: 3 and 4 also repair
bar 78, but 5 loses Tutti In Fila by ~140 ms for seventy bars, so the tracker's
sensitivity to it is chaotic and a number there would be tuned to one song.

A seventh is settled (2026-12-24): **the transcribed hits are placed on the grid
through the same map, for every song** (`drums.placement`, default; `own` keeps
a song on the old placement). The
transcriber places hits with a reading of its own -- bar 1, `dewander` (the pulse
over 10 s windows), `best_anchor_shift`, `parity_advice` -- and that second
reading sits a steady ~30 ms from the map the warp uses. With `placement: map`,
`placement.grid_clock`, the exact inverse of the warp's own clock (same plan, same
smoothing), places every hit instead, with none of the old corrections on top.
One fault found doing it is settled: **the detector fires 31.6 ms before the
attack**, by geometry, not tuning: a centred 2048-sample STFT frame hears an
attack as it enters the window, at `beats.ONSET_POINT` of the frame, so (0.84 -
0.5) x 2048 / 22050 (`transcribe.ATTACK_LEAD`); measured on the real part stems
against the map's detector, kick 32.3 / 29.0 ms, snare 28.6 / 29.4, hat 29.9 /
25.1 (Manlio / Tutti In Fila). It is what the old anchor nudge (+27 / +24 ms)
kept absorbing. So each detection is moved to its attack on the map's own onset
envelope (`placement.attacks`), and that is what a map places and what is kept;
side-stick evidence is still measured where the detector fired. Do not replace
`ATTACK_LEAD` with a tuned number.

**Why every song, although Manlio's score got worse.** Paolo, 2026-12-24: one rule
for every song. Against `drums-restored.mid`, by the class-at-slot scorer of
`tests/test_manlio_regression.py` through the site's own chain, old placement
313 / 168 / 3 errors (quantised / consolidated / restored), by the map 331 / 210 /
47 -- and it was taken apart difference by difference: only 4 of the 47 are review
edits that lost their hit; most are **consolidate's vote tipping** in two sections,
then stamped into every repetition. In theme-finale one tom the old placement left
off the grid at slot 5.38 lands on 5.0, which makes 2 odd bars of 6 into 3 and puts
a tom on 2.667 of every odd bar; in 34-40 the same with kick 1.667 against tom
2.333. In those bars the map puts the hits *closer* to the slots (5.00 and 2.99
against 5.08 and 3.13). So it is a knife-edge vote, not misplaced hits -- and the
answer key is the old placement's own vote, accepted by ear. Manlio's reviewed part
is not touched by this: the site has no `drums-detected.yaml` for it, so nothing
re-places it, and a song reviewed on the old placement can say `own` in Song facts
before it is written out again. `--no-map` places the old way for one run.

Gauge, stretched original vs the part's kick and snare, median / p90 (flux
detector, through the rendered warp): unquantised part 6.8 / 11.8 ms on Manlio
and 7.8 / 11.0 on Tutti In Fila (own placement 20.8 / 52.5 and 19.9 / 61.0) --
but that flux detector is the family `placement.attacks` snapped to, and the
review's independent time-domain detector reads Manlio **7.2 / 23.0** (over the
15 ms target) and Tutti In Fila 7.3 / 13.2. A second time-domain detector
(steepest 5 ms rise of a 2 ms peak envelope), through the map's clock instead of
the rendered warp so WSOLA's own transient shift is out of it, agrees: Manlio
3.6 / 15.9, Tutti In Fila 3.5 / 5.7 -- Manlio's tail is the detector's, not
flux's, and Manlio does not meet the target. The **finished part misses 15 ms on both
songs**: 9.6 / 25.0 on Manlio and 10.5 / 26.0 on Tutti In Fila (own placement
9.9 / 26.9 and 12.8 / 55.8). Every grid beat against the stretched original is
already 9.5 / 25.1 and 8.9 / 22.3 through the rendered warp, because the warp
keeps the groove (lam 1) and quantising takes it out -- a reason, not a pass.
Through the map's own clock (kick+snare part-stem onsets, refit map) every grid
beat is 7.2 / 18.7 on Manlio and 5.8 / 16.0 on Tutti In Fila, and that floor
explains **Manlio only**: its quantised part is 6.7 / 19.0, on-beat hits 6.8 /
18.9. Tutti In Fila's part is 7.4 / 23.2 with its on-beat hits at the floor (5.7 /
15.8); the rest is the **sixteenths**, played ahead of an even division of the
beat -- the `e` 10.8 / 35.8 ms (signed -6.6), the `&` 7.1 / 21.6 (-4.9), the `a`
13.7 / 30.7 (-13.7) -- and the worst tenth of the part's hits sat 0.2 ms from the
stem onset before `drums clean` moved them a median 26.4 ms onto the slot. That
is the drummer's feel inside the beat, which a per-beat map cannot carry and
the fixed, even grid removes on purpose (settled above). Manlio's triplets at 60
BPM have no such lean (the last triplet -1.9 ms). Not a placement fault; do not
"fix" it in the map. **Every hit of the part is on the grid** (Paolo, 2026-12-24: the
MIDI goes on to a humaniser, EZdrummer 3 or BFD3, so mechanical is right): `drums
clean` and the site snap a hit further than the 0.35-step tolerance too, and name it
(`quantize` report `far`) so its slot gets a look; `--keep-off-grid` is the old
behaviour. Snapping them moved Manlio's score 3 -> 5. Before that a hit more than
0.35 of a step from a line stayed where it was played (Manlio's
quantised part: 83 of 1,109 hits off the triplet grid by over 1 ms placed its
own way, **95 of 1,110 by the refit map -- the map adds 12**, restored 40 of
1,126 -> 52 of 1,136, up to 20.8 ms off even a 1/24 grid; Tutti In Fila 267 of
1,829 -> 33 of 1,826, restored 0 both ways).

How a song is placed is set on the site in Song facts ("How the new drums go on the
click", the facts PATCH's `drum_placement`: "" by the beats, `own` the old way) and
lives in the **server's** song.yaml (the server is its master); a change places the
take straight away through `drums_place`.

**What was heard is kept, and for a song placed by the map the site places it
again.** The listening half of `drums transcribe` (librosa) writes
`midi/drums-detected.yaml` for every song: every hit in seconds of the
recording, at its attack, names and velocities final. It is the **third**
seconds exception, with align.yaml's reason -- the seconds name moments of an
immutable recording. The placing half (`transcribe.place_heard`, then
`clean_merged_hits`, all pure) is `rambass drums place` and the site's
`drums_place` job (`hosted/place_jobs.py`), and both refuse a song that says
`placement: own`. For every other song the job is queued by itself when
the map, what was heard or the tempo changes (and when the declaration is made)
-- never over a take changed by hand or one nothing stamped, and new code alone
is no reason. `drums-raw.mid` records `practice/align.yaml` and
`drums-detected.yaml` as inputs, and counts `align.py`/`placement.py` as its
code, **only when the map placed it** (`Step.input_modules`,
`Step.only_when_recorded`), so `rambass stale` says so when the map moves;
placed the transcription's own way it records only bar 1 and the stems, and a
new beat finder or warp does not reach it through the code or the cascade. Every
reader of a stamp's song.yaml hashes goes through `provenance.fields_moved` (a
field the stamp predates is unset, not changed): `stale_report`, the place job,
the song page (`pieces._moved`) and the drum jobs (`drum_jobs._outdated`) -- the
song page missing it put a false "made before the last changes to the drum
settings" on every transcribed song. `placement.py` holds the
clock and the attack snap rather than `align.py`/`beats.py` on purpose: those
are in the code fingerprint of the site's `align fit` and `align warp` steps,
and code added there for the transcription would refit and re-warp every song on
deploy for output that had not changed. This does not gate the gig: no
declaration or no usable map, and the old placement runs as it always did.

**Bar numbers spoken out loud are Reaper ruler readings; bar numbers in
`song.yaml` are musical.** Paolo works from Reaper's ruler, where bar 1 is the
first count-in bar, so when he says a section starts at `22.3` he means Reaper
bar 22 beat 3 — musical bar 20 with a 2-bar count-in. Subtract
`count_in.bars` before writing anything down, echo both numbers back when
confirming, and never store the ruler number: `count_in.bars` is an editable
setting, so a stored screen position slides every section the day it changes.
The one place the ruler number belongs is a **Reaper marker label**, which is
numbered `section.bar + count_in.bars` so the marker list matches the ruler
underneath it. Same split as everything below — one clock for the music, one
for the screen, converted at the boundary and nowhere else.

`Timeline` distinguishes two clocks and so must you:

* `bar_beat_to_seconds()` — from the **musical** zero (bar 1 beat 1); the
  count-in is negative
* `audio_time()` — from the **first sample** of the rendered audio; this is what
  goes into Reaper, ffmpeg and subtitle files

Getting these two mixed up shifts everything by the count-in length.

## Architecture

The site and the player sit on top of the library; nothing in the library
imports them (`docs/hosted.md` is the site's contract):

| where | job | deps |
|---|---|---|
| `src/rambass/pieces.py` | what each song still needs: the site's state rules, pure | — |
| `src/rambass/hosted/` | the site: API, store (the only writer of song files), jobs, Drive | **fastapi**, sqlmodel (`server`) |
| `web/` | the pages: plain JS modules, no build step | — |
| `worker.py`, `remote.py` | the PC's side: heavy jobs, `pull`/`push` | stdlib |
| `player/` | Ramba Player | Electron, its own `package.json` |

The library is layered so the cheap deterministic parts have no heavy
dependencies:

| module | job | deps |
|---|---|---|
| `project.py` | repo layout, song lookup, slugs | — |
| `timeline.py` | bars ↔ seconds ↔ quarter notes | — |
| `pitch.py` | keys and tunings → semitones the recording moves to the gig | — |
| `manifest.py` | `song.yaml` load/save/validate | pyyaml |
| `drummap.py` | canonical instrument names → note numbers | pyyaml |
| `midiio.py` | `Hit`/`DrumPerformance`, MIDI read/write with tempo map | mido |
| `quantize.py` | de-flam, quantise, humanise, velocities — pure functions | — |
| `reaper.py` | `.rbs` build-script generation, **and reading existing `.RPP`** | — |
| `rpp.py` | the song's one `.RPP`: writing it, and merging the app's side into a person's | mido |
| `lyrics.py` | SRT/VTT/LRC/ASS cues, editing, checking, Whisper drafting | — |
| `gx100.py` | pedalboard MIDI, program map | mido |
| `video.py` | lyric cue parsing, ASS, ffmpeg render | — |
| `setlist.py`, `status.py`, `doctor.py` | running orders, progress, diagnostics | — |
| `arrange.py` | reviews a running order against set-list practice | — |
| `restore.py` | Stage 7: declared articulation, the missing-hits ledger, hand edits | — |
| `provenance.py` | which derived files are stale, and which of three reasons | pyyaml |
| `review.py` | the console's data layer: rebuild selection, step tables, notes ledger, A/B clip spans | pyyaml |
| `console.py` | the console's local HTTP server (`rambass review serve`), thin over `review.py` | stdlib |
| `ezrender.py` | drum MIDI → audio through a VST3 instrument, headless | **pedalboard** |
| `align.py` | bars ↔ seconds *in the recording*, and warping onto the grid | numpy |
| `beats.py` | the beats of the stems (onset envelope, tracking, rejection), and the lined-up gauge | numpy |
| `audio.py` | ffmpeg decode/encode, WAV write, loudness | numpy |
| `analyze.py` | tempo/beat/drift detection | **librosa** |
| `transcribe.py` | drum stem → hits; placing what was heard on the grid (`place_heard`, `place_song`: pure, the site runs them) | **librosa** (listening only) |
| `placement.py` | recording → grid seconds through the beat map (`grid_clock`), and a detection's attack (`attacks`) | numpy |
| `stems.py` | demucs wrapper | **demucs** |

Keep it that way: never import librosa, scipy, demucs or pedalboard at module
top level in anything outside `analyze.py` / `transcribe.py` / `stems.py` /
`ezrender.py`. Use `audio.require_module()` so a missing extra produces an
install hint rather than an ImportError traceback.

## Conventions

* Drum data is carried as **instrument names** (`kick`, `hihat_open`), not note
  numbers. Note numbers only appear at MIDI write time via a `DrumMap`. That is
  what makes retargeting to a different kit free.
* `quantize.py` functions are pure: performance in, performance out, plus a
  report dict. Do not make them touch disk.
* **A choked cymbal is its note plus aftertouch** (`midiio.CHOKE_S`), because General MIDI has no
  note for it and writing the ringing cymbal's alone lost the choke between the site's grid and
  the plug-in (2026-12-29). `read_drum_midi` reads it back, and anything that filters MIDI events
  has to keep `polytouch`. Measured on EZdrummer 3, EZX2_HardRock: **grab at 0.3 s, not 0.1** -- the
  crash swells in, and grabbed at 0.1 s Paolo heard none under the kick; a choke is judged by being
  heard *and then* cut, never by how quiet it gets. The aftertouch must be released or the next hit
  is 11 dB quiet.
* Anything random takes a **seed** (see `humanize`). Re-running the pipeline
  after changing one setting must not reshuffle the song.
* CLI errors: raise `ProjectError` or `AudioError` with a message that says what
  to do next. `cli.main()` turns those into a one-line message and exit code 2;
  anything else becomes a traceback, which is a bug.
* **One Reaper project per song, written by `rpp.py` and updated in place** (Paolo,
  2026-12-27; this replaces the old "no `.RPP` writing" rule). `reaper/<slug>.RPP`, never a
  second version beside it. `rpp.merge` changes only what carries an id the app gave out
  (`{52414D42-...`): plugins, levels, routing, recordings and a person's own tracks and
  markers are theirs. Write only lines Reaper itself wrote in the band's own projects. The
  whole-show project still goes through the ReaScript and a `.rbs`. `.RPP` *reading* is fine and is
  implemented in `reaper.parse_rpp`, validated against the band's real Reaper
  6.82 projects (`tests/fixtures/live-project.RPP` mirrors one).

## Facts that were verified, don't re-guess them

**The programmed drums are metronomically correct, at one fixed tempo per song.
This is settled — don't reopen it.** Paolo's reasoning: the drum track *is* the
live backing track, the band plays to it, and the album mix is only the source of
the pattern — it is never mixed into anything and is never heard after the
transcription. So an original take that breathes is not a problem to be followed
with a tempo map, and `tempo.changes` is not the answer to a wandering take. Do
not offer the "tempo map or fixed click?" choice again; `docs/workflow.md` step 1
records why it is closed.

The consequence is that **the tempo value has to be precise**, because every hit
is placed against it and 1% is three seconds of slip over five minutes. Verified
the hard way on Tutti in Fila: `librosa` reports tempo from tempogram bins at
`60 * sr / (hop * k)`, so near 117 BPM the only values it can *return* are about
112.4, 117.5 and 123.1 — a bin centre, not a measurement, and it moves when you
change `hop`. The real tempo of that song is 116.03. `analyze.refine_tempo`
sharpens the coarse estimate with a comb/DFT fit against the recording, and
`analyze.pulse_wander` reports how far the band sat from the fixed grid in
milliseconds. Both are pure numpy so they are tested without librosa. The old
per-chunk `drift_bpm` metric was removed: its resolution near 117 BPM was 5 BPM,
so it could never have answered the question the docs asked of it.

**Never send Bank Select (CC#0 / CC#32) to the GX-100**, from Python, the player
or a MIDI file: after it the unit stopped answering until its power was pulled.
A bare Program Change `n` loads memory `n`, so only `U01-1`…`U32-4` can be
selected. This was tested on the pedal in the `gx100` repo and is what
`gx100.py`, `player/lib/clock.js` and `docs/gx100.md` follow; where Roland's
MIDI Implementation suggests otherwise, the unit wins.

**Diversamente Giovani does not use the drum pipeline at all.** The band mixed
finished live backing tracks ("BASE") straight out of the album sessions with the
drums already in them. Every song on that album is `drums.origin:
backing-track`, which marks `stems`/`drums_midi`/`quantize`/`kit` as `n/a`. Do
not propose separating, transcribing or voicing drums for it — the remaining
songs need a base *mixed* in the album session, which is not a job for this repo.
Isolated drum stems, Aerodrums `.aer` files and per-song BFD3 presets are
recorded in `existing-work.yaml`. For the seven finished bases they are
provenance only. For the **six songs still needing a base** (Bambolina,
Orologiaio, Il Cellulare, Per Niente Stanca, Superman, Mandami un Faxe) they are
the drum source for that mixing session, and the album's electronic drums
(Aerodrums → BFD3) mean the best source is a **re-render from the BFD3 preset
plus the `.aer` capture** — five of the six have a preset — then the isolated
stem, then demucs extraction as a distant fallback. See "drum sources for the six
unmixed songs" in that file. This is still not a reconstruction job: nothing on
this album gets separated into part stems, transcribed, quantised or re-voiced.

**One drummer, one kit, one studio — for the whole of Tutti in Fila.** So a
level- or velocity-based heuristic tuned on one song of that album is expected
to carry to the other ten, and "it works on Manlio" is real evidence rather
than a coincidence. Two consequences worth acting on: a new detection threshold
should be checked against more than one song of the album before it becomes a
default, and a per-song override is a smell — if Manlio needs a different
number from Tutti in Fila, the rule is probably wrong rather than the song
unusual. Musical structure is of course still per-song; this is about levels,
decay and separation behaviour, which are properties of the kit and the room.

**None of that transfers to Diversamente Giovani**, whose drums are electronic
(Aerodrums → BFD3): no room, no bleed between close mics, and velocities that
came out of a sampler rather than a stick. Do not calibrate anything against
Tutti in Fila and then reason about that album with it. In practice this
rarely comes up, because that album is `drums.origin: backing-track` and never
enters the drum pipeline at all — but it matters for the six unmixed songs if
demucs extraction is ever used as the distant fallback described above.

`config/drum-maps/bfd3.yaml` is a **stub with blank note numbers** that falls
back to General MIDI — the real numbers depend on the per-song preset and must be
read off the plugin. Don't fill it in with invented values; same for
`_custom-template.yaml`.

Tempos for Diversamente Giovani in `songs/diversamente-giovani/existing-work.yaml`
came off the band's own production folder names and were cross-checked against
their lyrics docs. They are better than anything `rambass analyze` would produce
— don't overwrite them with detected values. The same file carries the band's own
review punch-list per base; `rambass countin` exists because four of the seven
finished bases are missing their count-in.

**An album track is longer than the song. `bars` is the band's part.** Many of
these recordings carry vocal material outside what the band plays — a sung
intro before the count, a held note after the last hit — and it is not played
at the gig. Manlio is the measured example: the final snare lands at musical
bar 78 beat 2, the band stops dead, and after two seconds of *digital silence*
there is a sung note running to bar 80. A drum stem covers the whole track, so
the transcriber duly found that note and reported it as a lone hi-hat at the
velocity floor in bar 79 — which reads exactly like a phantom and is nothing of
the kind. It is real audio, correctly detected, and simply not part of the
drum part.

Two rules follow. **Never derive `bars` from the audio duration** — nothing in
the pipeline does, `Timeline.bars_for_duration` is not wired to it, and it must
stay that way, because on these songs the file is longer than the music and the
difference is exactly the material to discard. Measure it, by ear, from where
the band stops. And **`bars` is what bounds the part**: `drums clean` trims to
it at both ends (a vocal intro sits at negative musical time, since the anchor
puts bar 1 at the band's entry), so an out-of-scope detection is removed by
fixing the manifest rather than by hand-editing MIDI that the next
re-transcription would regenerate. `bars: 0` means unmeasured, which is not the
same as zero, and trims nothing.

**Unmeasured is still covered to the end** (Paolo, 2026-12-29). Ten songs with `bars: 0` were
stretched for eight bars only, the old guess being the last section plus eight. For such a song the
beat fit looks to the end of the recording and writes `bars:` in `practice/align.yaml`, the bar the
recording ends in, and `Song.total_bars()` follows it: the warps, the placed drums, the click and
the Reaper project cover the whole take. It is **not** the song's length: nothing writes it into
song.yaml, `length_known` stays false, nothing is trimmed by it, and a `bars` measured by ear
takes over.

**EZdrummer 3's VST3 hosts headlessly, and the review candidate is rendered,
not bounced.** Measured 2026-08-24: `pedalboard.load_plugin` instantiates
`EZdrummer 3.vst3` in about 12 seconds with no window and no licence dialog,
and a *fresh* instance already has a kit, so it makes sound with no preset
wrangling. That was the open question in docs/review-ui.md's Gate R2 and it is
now closed — don't re-litigate it, and don't reintroduce the hand bounce as the
only path. `ezrender.py` + `rambass review render <song>` writes
`qa/candidate.wav`; `--candidate <wav>` still takes a hand bounce for a machine
without the plugin.

Three things there are deliberate, not gaps. **No remapping** — the file's note
numbers go to the plugin unchanged, because `config/drum-maps/ezdrummer3.yaml`
does not exist and invented numbers are worse than none; the render is exactly
as good as the song's declared map, which makes a wrong map audible instead of
silently corrected. **Not the base** — stereo off the plugin's master, written
to `qa/` and never `render/`, because the gig base is still mixed by hand
through the multi-out rig. **Not the song's kit** — a fresh instance is on
EZdrummer's default until a human chooses: `rambass review kit` opens the
plug-in's window and saves what was loaded there
(`config/review-kit.vststate`, per machine), which every render then plays on
and names. EZdrummer's own preset files are not `.vstpreset` and are not
spliced into the state by hand.

And the clock: the render puts **musical bar 1 beat 1 at sample 0, with no
count-in**, because `review.clip_spans` cuts candidate clips with
`bar_beat_to_seconds`. A rendered candidate carrying the count-in looks
perfectly fine on its own and is wrong against every reference clip by exactly
`count_in.bars` — the two-clocks mistake through the hardest door to spot.

**Ask an EZdrummer instance once.** Measured 2026-12-31: a second render call on the same instance
played the kick or nothing, whatever was waited, and said nothing was wrong. A part rendered in one
call is fine, which is why the candidate render always was. `kitsamples.py` (`rambass review samples
--push`, the grid's drum sounds) records all 26 drums at five strengths in one pass. Those samples are
the plug-in's: they go to the site's data folder behind sign-in, **never into this public repo**.

**The video track carries exactly one item per song, and it starts at the region
start.** A rendered lyric video runs on the *audio* clock, so it already contains
the count-in; starting it anywhere else drifts the words by the count-in length.
The title card is therefore the video's own lead-in (filling the count-in, which
has no cues on it) for a song that has cues, and a standalone
`video/<slug>-card.png` held for the whole region for one that does not. Do not
"improve" this by laying a card item over the head of a lyric video — that asks a
question about Reaper's compositing order that nothing here needs to answer.

**The two a cappella songs need a title card and nothing else.** `a-cappella` is
not an unfinished state: `reaper.required_artifacts` returns `("screen",)` for
them, so they count as complete once the card exists. Don't add backing track,
count-in or patch-change requirements back for them.

**Practice tracks are a side goal and must never gate the gig.** Per-member
minus-one MP3s and "the original mix with the new drums in it" are scoped in
`docs/practice-tracks.md` and not yet implemented. Two facts there are decisions,
not guesses: **Diversamente Giovani needs only `vocals` and `bass` separated from
the master mixes** — Vikingo practises against the previous gig's backing tracks,
so no guitar reconstruction and no time-warping happen on that album at all; and
**Tutti in Fila may have all its album guitars removed**, because the gig base
for those songs will be new drums plus guitar layers Paolo re-records. Don't
reintroduce guitar-layer preservation as a problem to solve.

**Nothing stands in for a sound that is not on the grid** (Paolo, 2026-12-29: *"why would we ever
fall back to the original when there's no current stretched file?? that will silently mislead
me!!!"*, then *"no fallback anywhere"*). The Sections tab had been playing the original under a
click and saying nothing. Now a page that judges something against the grid plays the current
stretched recording (the finished base, for a `backing-track` song) or **nothing, and says why**.
`align_jobs.on_click` names that one sound on the song page (`on_click`), and the web only obeys it
(`web/lib/onclick.js`): Sections, Last bar, the header player and the lyrics pages' default. Tempo
and Bar 1 play the original, which is what they measure, and say so. The drums page and the console
have an original only with both warps current (`review.on_the_grid`): `practice/drums-aligned.wav`
over `practice/no_drums-aligned.wav`, all four sides cut at the grid times (`review.GRID_CLOCK`),
so switching sides is a pure mute on the same beat. There is no recording-clock reference, no
whole-recording stand-in and no bar-1-by-ear playback any more. A sound somebody picks by name in
the lyrics editor is theirs to pick; nothing picks it for them. Do not add an "if there is no X,
play Y". A clip cut on the grid's clock has `~grid` in its name (`review.GRID_MARK`), and the
stretched drums are drums: the pitch switch never moves them (`hosted/pitch.recorded`).

**A third warp is the whole recording**, `practice/original-aligned.wav` (`align.warp_original`, from
the source file, not the two halves): what the lyrics editor plays and times against, so it is in step
with the new drums (Paolo, 2026-12-29: the band without drums and the drums alone "neither make sense"
to read along to). Made with the other two; nothing on the drums page rests on it, and a song whose
warps are older gets only this one. The song page's Lyrics card is the words as text and one button
into the editor; keep players and tools in the editor.

**On the band site the warp keeps itself current, and a stale one is not played.** Paolo: *"How would
my bandmates that don't run it locally do this if a song is out of sync and the warp file is
stale?"* `align_warp` is a server job (numpy and ffmpeg) that makes both warps one after the other
(768 MB container; measured peak 355 MB working set on Tutti In Fila) and the gauge, queued by
itself when the map, a stem or tempo/bars change and at start-up; "behind" is `review.warp_state`,
both warps' own provenance **without** the cascade, because a re-split drum stem leaves the map
describing the same recording. **Finding the beats is the server's too** (`align_fit`, numpy, see
above; 111 MB peak): queued by itself when a stem is split again or the tempo/bars change and the
map is missing or behind — never over a map changed by hand, nor an unstamped one with more than
bar 1 — before the warp, so the warp runs once with the new map. It keeps bar 1; `{"replace":
true}` measures over a hand-moved map on request. There is no PC `align_fit` any more.
**The site never guesses bar 1.** With no bar 1 in align.yaml the fit is not queued and refuses
if asked (`beats.NO_BAR_ONE`); the page offers "Write out the drums", whose transcription measures
it — **on the drum stem alone too**, because nothing the site makes is a part stem and the
single-stem path used to write nothing, so the button looped (0.364 s on Tutti In Fila and 0.708 s
on Manlio from the drum stems alone, against 0.352 and 0.692 from parts) — and a bar-1-only map
written later starts the fit (`MAP` is in `FIT_WATCHED`). A transcription of the current stem that
still left no bar 1 could not measure it, so the page stops offering it and asks for bar 1 by ear
(`align_jobs.BAR_ONE_UNHEARD`). Measured: the
first-strong-hit guess put Tutti In Fila's bar 1 at 14.270 s against the true 0.352 s (drums enter
at bar 7) and the map still looked healthy (517 anchors, 39 ms leave-one-out) — while the
transcription, the lyrics editor and the drums page all read align.yaml's bar 1 as measured. The
CLI guesses only with `--refit-bar-one`. The one place a bar 1 is offered from
listening is a `backing-track` song (`bar_one.py`, fixed tempo): a suggestion on the page, saved only
when a person presses Save. Its beat is chosen by the weight of every instrument, **not the bass**:
ForMayGrana's kick and bass push half a beat ahead, and going by them put bar 1 on the "and"
(marked by ear at 0.08 s; found 0.072). And the smoothing is **solved banded** (`align._pinned_solve`,
LDL^T plus the Takahashi recurrence for the leverages, O(N), no BLAS): the dense inverse in the
rejection loop took 101 s for 1800 beats single-threaded and 225 s with default OpenBLAS threads,
on the site's one light-job thread; banded, 1500 beats with 75 rejected take under a second.
The **gauge rests on the part as well as the warp**: a job's working copy holds only what it names, and the first deploy named no part, so neither song got a gauge; now a part written or changed after current warps is only *measured* (`align_jobs.measure`, seconds), never warped again, and `align-check.yaml` records the part's fingerprint (`beats.check_due`).
And **line endings are never a change** (`provenance.same_file`): Tutti In Fila's untouched map read
as EDITED on the server only because Windows wrote it CRLF. See docs/hosted.md, Jobs.

**One pitch switch per song, and the drums are never shifted.** The album records are a semitone
above the gig (Eb standard against D standard), and a bandmate practising wants the gig pitch in
one place and the record's own in another, never a mix of the two within a song. So the site has
one setting per song, "Gig pitch" / "Original pitch" (`web/lib/pitch.js`, a browser draft), and
every player reads it and follows a flick from where it was — not a toggle on each player, which
put the header player at one pitch and the Sections tools at another. **What moves is decided in
one place on the server** (`hosted/pitch.py:recorded`): the recording and what was taken from it.
The drum stem, its parts, `qa/candidate.wav` and the kit's samples have no pitch to match and a
pitch shifter smears exactly the transients they exist to judge; the backing track is made at the
gig pitch already. The browser only ever says gig or original — `/drums/clip` takes the song's own
shift whatever number arrives, and so does `/preview` — so a new player cannot get the rule wrong by re-deriving it. How
far is `rambass.pitch.recording_shift`. **Every key is chord shapes, never what is heard** (Paolo,
2026-12-29: "I always refer to what are the shapes on the guitar"; `recording_key` used to mean the
sound, and Tutti In Fila was shifted two semitones for one): `key` at the gig, `recording_key` on the
record when it differs, and the tunings say how they sound. Major against minor is refused rather
than guessed — by the facts PATCH, at the door. It is deliberately **not** a manifest problem
(`Song.advisories()`, said by `rambass check` as a warning that does not fail it, and on the song page): a pitch fact is only for
listening, and a hand-edited song.yaml with one must not stop the drum pipeline from loading it.
The tunings stand in.

**Warming the other pitch is a guess, and a guess never makes room.** `Previews` queues the shifted
copies of a song with a shift as guesses, and `_make` fits each into what the cache has *when its
turn comes* (measuring when queued does not work: every song's warm job runs before any copy is
made, so it is one number for the whole site). A guess that does not fit is dropped, with every
guess behind it, and never `_trim`s. Nor may the *next* request trim for it: the guesses are the
newest files, so trimming by age evicted the copy somebody listened to one request later. So the
cache is least recently **heard** first (`Previews.heard` touches a copy as it is sent) and a guess
is stored with an mtime older than anything (`GUESS_MTIME`), so it is trimmed first until somebody
plays it. Somebody asking for it, even mid-encode or mid-measure, makes it an ordinary request, and
a guess that fails is not remembered as `failed` — that would tell a person pressing play a minute
later that their file "may be damaged".

**The stack's zoom is a view and only a view.** The wheel zooms about the
pointer (`viewX` out, `sectionAt` back, converted in those two places and
nowhere else) and the peaks are re-measured over the visible window rather than
stretched — but nothing about it touches what plays, what is audible or what
loops. The loop stays the whole section at any zoom: Reaper's loop is a time
selection, not a view, and letting the window define it would silently change
what a review pass hears. See `docs/review-ui.md`.

**The review sidebar follows a deliberate placement, never the playhead.** The
notes lane draws one dot per noted position and the sidebar shows the notes at
*the focus* — set by a click or drag on the stack, a `[`/`]` step, a `,`/`.`
nudge, or filing a note. Not by `updatePlayhead`, which runs on every animation
frame while a section loops: a sidebar wired to that would rewrite its own list
sixty times a second and move its own controls under the pointer clicking them.
A dot answers with the note's **own** bar and beat rather than the snapped
pixel, because a note filed at 1/12 is unreachable by a playhead snapping to the
song's 1/3. And the dot colour is "what is left to decide here", so a position
carrying both a promoted note and an open one reads **open**.

**The wave gain is measured for the stack, so a landing clip repaints the
stack.** `waveRef` is the loudest thing on either lane and both are drawn with
it, so `ensurePeaks` cannot paint one lane: it would draw against the gain from
before anything decoded (floored at `WAVE_FLOOR`, i.e. 20x, so everything
saturates — what Paolo saw as "truncated waveforms on first load that come right
when I cycle the scale"), and the second clip to land moves the number the first
lane was already drawn with.

**A candidate newer than its MIDI is not evidence that it is current.**
`review.candidate_state` also asks `provenance.stale_report` whether that MIDI
is itself behind `song.yaml` (`midi_behind_manifest`) — promote, re-render, skip
the rebuild, and every mtime is in the right order while neither the grid nor
the audio has the addition. Only `stale` counts, cascade included; `edited` is
deliberately excluded, because a candidate rendered from a hand-drawn MIDI is
exactly right and a rebuild would discard the edit.

And every
switch on that screen — side, band layer — is a **mute** on elements that are
all already playing: Paolo asked for it directly ("need to keep playing when
toggling other instruments on or off"), and a paused element restarted on unmute
returns a frame or two late, which is a flam in a tool built to judge flams.

The rules that scope carries:
no practice command writes to `render/` or edits a musical field in `song.yaml`;
practice stages are **not** added to `manifest.STAGES`, because the board's
denominators measure the show; and a practice track is allowed to be imperfect
where a base is not. The gig session and the rebuilt drums are the deliverable
that has to be right.

**The verses of Manlio are played side-stick, and that is declared, not
detected.** Measured on the kit mix: the 180-500 Hz share at a verse backbeat is
0.08-0.10 against 0.40-0.48 at a real snare backbeat, with the snare stem 14-19
dB *quieter* than the hat stem instead of 16-31 dB louder. A rim click never
reaches the shell, so it has no body, and being nothing but a high-frequency
transient the separator hands most of it to the hi-hat. `label_sidesticks`
catches verse-1 and verse-3 from that. It does **not** catch verse-2, and the
reason is not a tuneable constant: across all 941 hat and cymbal stem detections
the hat stem's 5-11 kHz share is 0.17 at a verse backbeat and 0.85-0.96
everywhere else, but verse-2's clicks read 0.84-1.00 — a hi-hat's own spectrum.
Paolo can hear a cross-stick in context; the spectrum there cannot. So
`sections[].backbeat: sidestick` declares it, and that is **arrangement
structure, not a threshold override** — the same category as the section list or
`drums.subdivision`. Do not try to detect verse-2 acoustically; it has been
tried.

The declared backbeat is stamped at **one even velocity** and the reason is a
scale error, not laziness: `scale_velocities` works per instrument, so a hit
found in the hat stem carries a number meaning "loud for a hi-hat" and renaming
it to a rim click makes that number meaningless. The reference is the median of
whatever was measured on the right instrument (v45 on Manlio, which is the floor
and correct — a rim click here is 25-30 dB below the same drummer's snare and the
velocity range only spans 30 dB). Its audible level is a kit decision, and it
**lives in `song.yaml` as `drums.backbeat_velocity`**, not in a flag. Paolo heard
the first result and said the clicks were "barely audible": all 50 on Manlio came
out at v45 under hi-hats at 75-98 and snares at 109. Manlio now declares
`backbeat_velocity: 96`. `drums clean --backbeat-velocity` still overrides for a
listen, but a value only in a flag is gone at the next re-run — same argument as
`drums.subdivision`, and `rambass stale` reports the field when it changes. 0
means "not decided", which is not velocity 0: the measured median is used then.

**A hi-hat is never loudness evidence.** `suppress_cross_stem_bleed`'s `exclude`
list means "quiet by nature", and that disqualifies an instrument from *both*
roles — neither deleted as bleed nor believed as the loud partner that deletes
something else. Trusting them in one direction only is what deleted 99 real hits
on Manlio, 44 of them kicks, because a rim click's leak into the hat stem read as
a v122 accent. A closed hat cannot out-shout a kick.

**Crash-versus-open-hat cannot be settled acoustically on this material, and
four attempts are on record.** `split_cymbal_runs` lists three (decay at
200/500/900 ms, attack centroid, hat coincidence, cymbal/hat level ratio, long
sustain at 0.6-1.2 s) and the fourth is decay at +250 ms: across the 243
measurable cymbal-stem hits on Manlio the median is −16.8 dB, the p90 is +3.0,
and 114 of 243 ring at or above −14 dB. Long ring is the *normal* case in that
stem because an open hat's wash lives there too. What does separate is **musical
position**: the ten cymbal hits within 0.6 beat of a section start decay at a
median +3.4 dB against −19.2 dB for the other 233, and nine of ten are v83+. So
`restore.crash_candidates` reports boundary crashes and everything else goes on
the checklist. Do not propose another spectral test.

**A `swap-hit` note is one decision, and it promotes to two edits.** Right
place, wrong drum — the open hat that should be a crash, the crash that should
be `crash_2` — carries both instruments (`instrument` is what is playing,
`swap_to` what it should be) and `review promote` writes a removal *and* an
addition at the one position. That is the shape `restore.apply_edits` was built
for: removals run first, so the swapped-in hit cannot be deleted by its own
swap. A swap with no target is skipped rather than guessed at, because that is
precisely a `wrong-instrument` note — the kind that means "not that drum, and I
do not know which one yet" — and the two must not collapse into each other.

**A removal cannot delete a hit `drums.additions` declares.** `restore.
apply_edits` applies removals to the performance it was handed and adds the
additions *afterwards*, so a removal naming a declared hit matches nothing and
the addition puts the hit in regardless. This is not a quirk to work around in
one place: it is why `review promote` edits the **declaration** when the hit is
a declared one — a swap rewrites that addition's instrument in place, an
extra-hit retracts it — and only writes a removal for a hit the transcription
found. It cost a whole review pass on Manlio, where `drums missing --propose`
had declared the crash at bar 9 beat 4.667 and the promoted swap produced a part
with the crash *and* the hi-hat while every screen said it had worked. A pair
written by hand still resolves the old way (it is how a transcribed hit's
velocity gets re-voiced) but `apply_edits` reports it as `contradicted` and
`drums restore` says so out loud. Don't "simplify" this by making removals win
over additions in `apply_edits`: that silently breaks the re-voicing idiom, and
the declaration is the thing the edit is actually about.

**The notes ledger holds one entry per thing heard.** `add_note` de-dupes on
`observation_of` (bar, beat, phase, kind, instrument, swap target — never the
comment, never the status), and `merge_notes` folds a note that only *corrects*
an earlier one: a `swap-hit(X→Y)` collapses into a `missing-hit(X)` at the same
position, and chains do too, because "I added a tom_mid then swapped it for a
tom_high" is one missing tom_high. Both are silent in the console (the chip is
already on screen) and both refuse to guess: a merge only happens when the two
halves are in the same promotion state, or the ledger would claim something
`song.yaml` does not say. An `extra-hit` is never merged away.

**Promote has an inverse, and the review loop is one act.** `review demote`
takes a promoted note's edit back out of `song.yaml` and reopens the note,
matching on the same `(bar, beat, instrument)` triple `promote` keyed on — so
the console never has to tell somebody to go and hand-edit the manifest, which
was the one place the loop leaked. And promote → rebuild → re-render is one
button (`shift`+`R`), because it is what a review pass runs every time: the
promotion is saved to disk *before* the rebuild (which runs `drums restore` as a
subprocess and reads `song.yaml`), the render is *last* (or it renders the part
from before the rebuild), a failed rebuild does not go on to render, and a run
with nothing rebuilt and a fresh candidate renders nothing at all. The three
commands stay separate as well — promote alone is how the `git diff` gets read
before anything touches the MIDI.

**A section-wide re-voicing is one declaration, not 66 edits.**
`sections[].voicing: {hihat_open: ride_bell}` — Paolo, on Manlio's finale: *"in
theme finale move all hihat_open to a ride"*, which is 66 hits. As `swap-hit`
notes that is 66 removals and 66 additions, every one pinned to a bar.beat, so a
re-transcription that moves one hit by a triplet leaves stale removals and the
section half re-voiced. `restore.revoice_sections` applies it in `drums restore`
**before** the additions, so a declared hit still wins and a hi-hat deliberately
declared inside a re-voiced section stays one. Two things there are deliberate:
**the velocities are kept** (unlike a single swap, which takes the target
instrument's median — 66 hits carry a figure, Manlio's finale runs 111, 96, 106,
82, 83, 84, 84, 77, 89, 89, 90, and flattening it would delete the part while
renaming it; this is the retarget instrument names exist to make free), and
`sections` is now in the restore step's provenance fields, or a voicing change
moves nothing `rambass stale` watches. `BACKBEAT_ARTICULATIONS` stays a closed
list of two and says of itself that it is not a general re-voicing facility —
this is the general one, and the two do not merge.

**A continuous hi-hat run is not recoverable from this audio, so it is
declared.** 89 of Manlio's 207 review notes are a hat pattern the pipeline got
wrong, 66 of them holes in a continuous run — the largest single cause. Three
routes were measured and all fail: the threshold sweep (0.55/auto is the best of
twenty `consolidate` settings), the hat-stem flux probe (2.5x separation on a
median of 0.001 in `chorus-1`, against 20-50x everywhere else, because the
crashes on beats 1 and 3 leave nothing in that stem to find), and occupancy,
which cannot even rank the two cases correctly — `chorus-1` is a continuous
triplet run reading **6 of 12** slots and `chorus-2` is a genuine shuffle reading
**9**. So `sections[].hats` declares it (`run`, `shuffle`, or a mask of `x` and
`.`), same register as `voicing:` and `backbeat:`, and `restore.fill_hat_runs`
applies it before the re-voicing so a ride run is two lines. `backbeat_hat` was
folded into it rather than shipped: verse-1's and verse-2's truth is a hat on all
twelve triplet slots, so `hats: run` covers the side-stick holes as a side
effect. It fills holes only — never moves, re-voices or overwrites a hit the
transcriber found, because those carry the section's real velocities. Worth 81
recovered holes and 140 → 78 errors on three sections; it also adds 19 hats the
review pass lacks, almost all in the **partial bars at either end of a section**,
which is a caution for filling the field in and not a reason to round the spans.
`rambass sections --hats` proposes a mask and never writes one. Do not add
another audio pass for this; see `docs/transcription-lessons.md`.

**The last bar of a section is the one least likely to repeat, so `consolidate`
stops at a stop.** Its docstring owns the fill problem; the mirror case was
undocumented and cost a third of Manlio's extra-hit edits — the voted pattern was
stamped into every repetition *including the last*, where the band has already
lifted off into the break (bar 17 stops dead at beat 3 and six hits were stamped
over the silence; bars 32 and 54 the same). `stop_beats` is **1.25** and the
sweep is the argument: 0.5 → 163 errors, 1.0 → 161, **1.25 → 145**, 1.5 and 2.0
→ 145 as well. Everything below 1.25 is *worse than not doing it at all*, finding
the same ten phantoms and taking 17-19 real hits with them, because at that width
the rule stops reading "the band stopped" and starts reading "this bar is missing
a hit at the end" — the case the vote exists to repair. It is a plateau, not a
peak. An **empty** bar is never a stop (there has to be playing for it to stop
after) and the constant assumes a **dense** grid, so a sparse pattern wants
`stop_beats=0` rather than a smaller number. `quantize.stopped_bars` is shared
with the hat fill deliberately: a declared `run` that ignored the stop would put
twelve hats straight back into bar 17.

**A quiet snare is a phantom and a quiet anything else is not.** Of the
velocity-floor hits in the six sections `consolidate` skipped on Manlio, **6 of
7 snares are phantoms** while all 11 floor hi-hats, both toms and the kick are
real — the snares Paolo kept run a median of v107. This is "a hi-hat is never
loudness evidence" pointed the other way: a snare is the one instrument whose own
quietness is evidence against it, because this drummer's soft strokes on that
drum are side-sticks and ghost notes that land in other lanes. So
`PHANTOM_FLOOR_INSTRUMENTS` is one entry long and a module constant rather than a
setting. Generalising it to every instrument at the floor scores 155, worse than
not having it; folding in `sidestick` — the obvious simplification, same drum —
scores 141 against 140, because a rim click is 25-30 dB below the same drummer's
snare and the floor is where a *real* side-stick lives. It applies **only** where
the section was skipped (a voted section has agreement, a better instrument than
level), and 50 is the floor plus slack rather than the best score: 55 would score
139 on this song and is not taken, because one drummer and one kit means the
number has to hold for the other ten.

**A boundary hi-hat rule was measured and left out.** Ten notes are an open hat
or foot splash near a section change, and copying `restore.crash_candidates`
looks obvious — but two of the ten sit 16 and 26 beats from any change, and every
formulation of the rest lands between 0% and 28% precise (best: 18 candidates for
5 right, on a velocity gate fitted to five hits whose v83-97 overlaps the v45-121
of the 38 that are not). `CRASH_CANDIDATE_VELOCITY` had a 23 dB decay separation
behind it; there is no acoustic story here. And `NOTICEABLE` exists precisely
because 170 single hi-hats once buried the crashes and toms in the ledger. The
*observation* is real — eight of the ten are in the last bar before a change, so
listen to it — but a hat somebody hears there is an ordinary `swap-hit` note.

**Hand edits go in `song.yaml`, never into the Reaper MIDI item.**
`drums.additions` and `drums.removals` are bar-anchored, reapplied by `rambass
drums restore`, and ticked off by `rambass drums missing`. A crash drawn into the
MIDI item is gone at the next `drums transcribe`, which is how a Stage 7 pass
gets silently redone from scratch and how somebody loses track of what is
finished. `rambass stale` reports a file that differs from what the command wrote
as `edited` rather than `stale`, precisely because the risk there is the opposite
one.

**A derived file can be stale three ways and only one of them is a timestamp.**
An input changed, `song.yaml` changed, or **the code that produced it changed** —
and the third is the one that actually happened: a `drums-quantized.mid` two
commits old, newer than everything it was built from, holding an articulation
since corrected. `provenance.py` stamps all three and `rambass stale` says which
moved. It **never** rebuilds: a re-transcription is minutes of CPU and can change
the part under you. Note also that `missing` and `unknown` do not cascade
downstream — only `stale` does — because otherwise a song where nothing has been
built is a wall of red and the report gets ignored.

**Section names carry meaning, and the rule is Paolo's.** *"If the sections are
named exactly the same, use exactly the same part. If they are the same name
pattern (eg: verse-2 vs verse-3) check the structure but should not match
exactly."* So:

* **Identical names are one part.** `consolidate` pools every section sharing a
  name into a single vote and stamps the result across all of them, so they come
  out bit-identical. Give two sections the same name only when you mean that.
* **A name *family* is not a pooling key.** `verse-1`, `verse-2` and `verse-3`
  vote separately and are free to differ, because they are structurally alike
  but the later ones add hits and swap hits for the dynamics of the song.
  Measured on Manlio: all three verses put the snare in at their own bar 9, but
  verse-2 and verse-3 also thin the closed hats from ~11 a bar to 6 where
  verse-1 keeps them. Same shape, different part. Never pool on a prefix.
* A section that steps up inside itself gets its own name (`verse-2-lift`),
  because a pattern present in 4 of 12 bars is 33% against a 0.55 threshold and
  Stage 6 would delete it and stamp the quiet pattern over the lift.

**A bar can be kept as it is** (`drums.held`, ticked on the site's drums page): the hits it has on
screen are written down and put in place of whatever evening out, `hats` or `voicing` would make of
that bar; `drums.additions`/`removals` still go on top. It used to be "keep as played"
(`drums.keep` alone), and Paolo ticked it on a corrected bar and watched the fix revert
(2026-12-30): the corrections sat on the evened-out bar, and keep swapped the bar under them. So
**Keep never changes what is on screen**, this bar or any other: before the first evening out it
also sets `drums.keep` (no vote, so a fill stays out of the pattern), after it only holds, because
taking a vote away moves other bars. `drums.keep` alone is now only "Put this bar back as it was
played". It still counts towards `min_repeats`, but a vote never runs on fewer than three bars once
something is held back. Saving sections on the site remakes the drum part by itself
(`drums_follow`); the *first* evening out is still a person's press, and a part changed by hand is
never replaced.

**A take written at a tempo a hair from the song's** (`midiio.follows_tempo`, within 0.5%) is read
by bars and beats when it is cleaned, and hits of the finished part still sitting at their drifted
times are moved onto them (`midiio.settle`). Tutti In Fila was written at 116.03 and set to 116:
80 ms out by the end, and a downbeat kick landed in the bar before, where it swallowed an added one.
**Only off-grid hits move and no vote is run again**, although the old vote was itself thrown off by
the drift in the later bars: voting again would change bars somebody has already corrected. A
larger tempo change means the tempo was wrong, and the hits stay at the seconds they were played.

**Sections need not start on a bar line, and `consolidate` handles that itself.**
Paolo: *"with odd timing we will rarely fit into a .1 start of section
generally"*. Manlio's verse-2 runs from bar 20 beat 3 to bar 28 beat 3 (its
lift carries on to 32.3 as its own section — see songs/tutti-in-fila/09-manlio/song.yaml,
which is the ground truth when a doc disagrees). The
repetitions still tile the **bar** grid — a one-bar figure repeats every bar
whichever beat the section began on, because a section boundary does not move
where beat 1 is — but each slot is judged against the repetitions it *could*
have appeared in, so the half-bars at either end are voted on like everything
else. Do not "simplify" this by rounding spans to whole bars: that throws away
evidence *and* leaves those half-bars unconsolidated inside a consolidated
section, which is the exact incoherence Stage 6 exists to remove.

`arrange.py` deliberately **does not generate** a running order. Sequencing is a
musical judgement; what a tool can usefully do is catch what a human misses in
their own list. Don't add an auto-sequencer — add checks.

Each song's `character` block (genre, energy, heaviness, standing, role) is the
band's own read of itself, not anything derived from audio. Energy and heaviness
are separate axes on purpose: Il Phurgone is high energy and not heavy at all.
Never collapse them.

## Testing

`pytest` — `tests/` builds a throwaway project in a tmp dir and exercises
manifests, timeline maths, MIDI round-trips, quantising, build scripts, GX-100
mapping and lyric parsing; `tests/hosted/` runs the site (needs the `server`
extra). `node --test web/tests/*.test.*js` runs the pages' tests. All of it runs
without ffmpeg, librosa or demucs. Anything needing those must be skipped, not
required.

`ruff check .`, `pytest` and the web tests are the gate;
`scripts/gate.sh` runs all three, pytest in four shards.
(`make test` is the same as `pytest`, but `make` is not installed on Paolo's
machine — and `.venv` is a `uv venv`, so it has **no pip**: install extras with
`uv pip install -e '.[lyrics]'`. `uv sync` removes every extra it is not given.
Every install hint the CLI prints resolves the installer that exists rather than
assuming pip; `rambass doctor` names it.) To see a change on the site:
`python scripts/dev_live.py`.

**Build new features test-first.** Write the failing test before the code —
every time, including when the change looks too small to need one. This is not
a style preference, it is what stops the drum pipeline regressing: the
algorithms here are tuned against one song by ear, and a threshold that fixes
Manlio silently breaks Tutti in Fila unless a test pins the behaviour down.
Every tuning decision that was arrived at by measurement gets a test that
would fail if someone "simplified" it back.

Two rules that follow from that:

* **A number that came from a measurement gets a test naming the measurement.**
  The comments in `transcribe.py` are full of hard-won constants (the kick's
  0.18 dominance, the 1.8x look-ahead, `CRASH_SUSTAIN_RATIO`). A constant with
  a story and no test is a constant somebody will "clean up".
* **Verification you did by hand belongs in `tests/`, not in the transcript.**
  If you checked a fix with a one-off script or a hash comparison, that check
  is the test — write it down. An md5 you ran once protects nothing.

The pure-function layering is what makes this cheap: `quantize.py` is pure by
design, and the hit-list passes in `transcribe.py` (`gate_quiet_hits`,
`split_cymbal_runs`, `merge_hat_pairs`, `suppress_crash_bleed`,
`enforce_playability`, `resolve_collisions`) all take `list[Hit]` and return
`list[Hit]` plus a count. None of them touch audio, so all of them are testable
without librosa. Keep new detection logic in that shape for the same reason.

## Git workflow

**Two developers, both working directly on `main`** — commit to `main` and push;
no feature branches or pull requests unless explicitly asked. Because the other
one may have pushed at any time:

* **Before starting work, and again before a new feature, run `git pull --rebase`.**
  A `SessionStart` hook (`scripts/check_remote.py`) says whether GitHub's `main`
  has commits that are not here; it only reads, and a long session outlives it.
  With uncommitted changes in the tree use `git pull --rebase --autostash`, and
  never discard either side to get past a conflict.
* **Before pushing, pull again** and run the tests on the result. Never force-push
  `main`.

A push does not deploy (`docs/DEPLOYING.md`). A deploy carries everything on `main` up to the deployed commit,
the other developer's work included. Whoever can push to `main` effectively controls the server.

History note: the repo was created empty and the first push landed on a
`claude/...` branch, which GitHub then made the default. `main` was created from
that history, so the two are identical up to commit `0041f9a`. The
`claude/ramba-backing-track-tools-wx0lam` branch is dead — if it still exists,
it can be deleted once GitHub's default branch is `main`.

## Don't

* Don't commit audio or video. `.gitignore` covers it; check before `git add -A`.
* Don't invent Reaper `.RPP` internals or drum-VST mappings.
* Don't add a dependency to the core tier without a real need — the point of the
  layering is that a laptop at a venue can run the core commands.
* Don't tell somebody to install ffmpeg without checking `RAMBASS_FFMPEG` first.
  On this machine ffmpeg 9.0 is installed under
  `%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg_...\bin` and winget
  linked none of it, so every audio command failed with an install hint for
  something already installed. Point the variable at the folder — persistently,
  at User scope, or the same error is back in the next shell. `audio.locate_tool`
  also searches the two winget portable roots as a **last** resort, so an
  unconfigured machine works too; that order (override, PATH, discovery) is
  deliberate and tested. A set-but-wrong override stays an error rather than
  falling through to either, and `doctor` names the route it took, because
  labelling a discovery "(via RAMBASS_FFMPEG)" sends the reader to inspect a
  variable that is not set.

## Deploying

Read [docs/DEPLOYING.md](docs/DEPLOYING.md) before deploying. In short: push `main`, then `scripts/deploy.sh` (Linux/macOS) or `scripts/deploy-production.ps1` (Windows). Both run the tests (`scripts/gate.sh`) first. Pushing does not deploy. Do not skip the tests unless asked to.
