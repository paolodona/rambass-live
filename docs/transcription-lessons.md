# What Manlio's review pass taught the transcriber

Manlio is the one song on *Tutti in Fila* that has been through a full review
pass, so its 207 notes and 205 promoted edits are the only ground truth in the
repo about where the drum pipeline is actually wrong. This is what came out of
scoring the pipeline against them: three rules that shipped, one that did not,
and a list of things not to try again.

Everything here is measured against the four tracked files:

| file | role |
|---|---|
| `songs/tutti-in-fila/09-manlio/midi/drums-quantized.mid` | input to `consolidate` |
| `songs/tutti-in-fila/09-manlio/midi/drums-consolidated.mid` | what the pipeline produced before this pass |
| `songs/tutti-in-fila/09-manlio/midi/drums-restored.mid` | **ground truth** — Paolo's promoted edits applied |
| `songs/tutti-in-fila/09-manlio/qa/review.yaml` | the notes, with `section`, `kind`, `instrument`, `swap_to` |

`tests/test_manlio_regression.py` is the harness, and every number below has an
assertion behind it. Dates: measured 28 Aug 2026.

## How the score works, and why the denominator matters

`(tp, missing, extra)` over the **whole song, all fifteen sections**, matching on
**placement class** at the song's own grid slot.

Class rather than instrument — the five hat-family instruments collapse to
`hat`, the crashes to `cymbal`, snare and side-stick to `snare`, the six toms to
`tom` — because placement and voicing are separate questions. Whether a hat
belongs at a slot is Stage 6's business; which hat it is is Stage 7's, and the
declarations answer that separately. A slot carrying both a closed and an open
hat is one hat as far as placement goes.

Grid slot rather than proximity in seconds, which is the same choice
`restore.missing_hits` already makes and for the same reason: both files were
quantised to the same grid. The two are **not** interchangeable — collapsing each
class at 60 ms instead scores 163 where the grid form scores 154. The nine are
hand-placed additions off the triplet grid (bar 15 beats 4.167, 4.5, 4.833 and
the bar 63 tom run) which are 167 ms from their neighbour: two events at 60 ms,
one slot on the grid.

Two cautions that come with scoring the whole song. The ground truth is
**partial** outside the sections Paolo has marked done, so the absolute figure is
a tripwire and the **deltas** are the evidence. And any narrower set of sections
gives different numbers for the same file, so a figure quoted without its
denominator means nothing.

Baseline, and where the three shipped rules land:

| | tp | missing | extra | errors |
|---|---:|---:|---:|---:|
| `drums-consolidated.mid` as committed | 961 | 126 | 28 | **154** |
| + the stop rule | 960 | 127 | 18 | **145** |
| + the phantom-snare gate | 959 | 128 | 12 | **140** |
| + `hats: run` on three sections (simulated) | 1040 | 47 | 31 | **78** |

The first three need no line of `song.yaml`. The fourth is a declaration Paolo
has to make by ear, and it is worth more than the other two put together.

## What the 207 notes are

Grouped by what would have to change to prevent them:

* **89 are a hat pattern the pipeline got wrong**, 66 of those holes in a
  continuous hi-hat run. The single largest cause, and not recoverable from the
  audio — see below. Now declarable as `sections[].hats`.
* **28 are extra hits**, of which a third are the pattern stamped over a bar
  where the band had stopped, and the densest cluster is velocity-floor snares
  in the breaks. Both now handled in Stage 6.
* **26 are in `break-1` and `break-3`**, the second-densest edit region, with 17
  in bar 63 alone. These are 2-bar sections, below `min_repeats`, so the vote
  never ran on them.
* **10 are an open hat or a foot splash near a section change.** Tried to
  automate; failed. See "measured and rejected".
* The rest are cymbal naming (`crash` vs `crash_2` vs open hat), tom pitch, and
  the finale's ride bell — all already on record as undetectable and all already
  declarable.

## Rule 1 — `consolidate` stops stamping over a bar that stopped

`quantize.consolidate` owns the fill problem in its own docstring: a fill is the
bar that does not repeat, so no threshold keeps it. The mirror case was
undocumented and cost a third of the extra-hit edits — the voted pattern was
stamped into **every** repetition including the last, which is the one least
likely to repeat, because it is where the band lifts off into the break.

Bar 17, the last of `verse-1-lift`: the input's detections stop dead at beat 3
and the vote stamped 3.333, 3.667, 4.0 hat, 4.0 snare, 4.333 and 4.667 over the
silence. Bars 32 and 54 are the same bar of `verse-2-lift` and `verse-3-lift`.

`ConsolidateSettings.stop_beats = 1.25`. The sweep:

| `stop_beats` | dropped | phantom | real killed | errors |
|---:|---:|---:|---:|---:|
| 0.0 (off) | 0 | 0 | 0 | 154 |
| 0.5 | 29 | 10 | 19 | 163 |
| 1.0 | 27 | 10 | 17 | 161 |
| **1.25** | **11** | **10** | **1** | **145** |
| 1.5 | 11 | 10 | 1 | 145 |
| 2.0 | 11 | 10 | 1 | 145 |

Two things there matter more than the winning row. **Everything below 1.25 is
worse than not doing it at all**: it finds the same ten phantoms and takes 17 to
19 real hits with them, because at that width the rule stops reading "the band
stopped" and starts reading "this bar is missing a hit at the end", which is the
case the vote exists to repair. And **1.25 is a plateau, not a peak** — 1.25, 1.5
and 2.0 fire on the same three bars — so the constant is not balanced on a knife
edge between two songs.

A whole beat of silence inside a bar of continuous triplets is a stop, and a
drummer who stopped is information rather than a dropout: the same argument
`bars` makes for bounding the part.

The one thing the constant assumes is a **dense grid**. Manlio plays twelve hat
slots to the bar. On a pattern that only plays the four beats, a bar that merely
loses its beat-4 hit has two beats of silence behind it and reads as a stop.
`stop_beats=0` is the escape hatch for such a song; a smaller number is not, per
the sweep.

An **empty** bar is never a stop — there has to be playing for it to stop after,
and an empty bar is exactly the case the vote is for.

`quantize.stopped_bars` is the helper, shared with the hat fill, and it measures
inside a bar intersected with the section: `verse-2-lift`'s last bar is the two
beats it actually has, because `chorus-1` starts at bar 32 beat 3.

## Rule 2 — a velocity-floor snare in an unvoted section is a phantom

`min_repeats: 4` means a 2-bar break is passed through untouched, so every
detection artefact in it survives. Velocity-floor hits (v ≤ 50) in the six
sections `consolidate` skipped:

| instrument | hits | phantom | real | in the rule? |
|---|---:|---:|---:|---|
| snare | 7 | **6** | 1 | **yes** |
| hihat_closed | 11 | 0 | 11 | no |
| sidestick | 3 | 1 | 2 | **no** |
| hihat_open | 2 | 0 | 2 | no |
| tom_mid | 2 | 0 | 2 | no |
| kick | 1 | 0 | 1 | no |

The snares Paolo kept in those sections run a median of v107. The hats, kicks and
toms at the floor genuinely play that quietly.

**The asymmetry is the finding.** This is the existing "a hi-hat is never
loudness evidence" rule pointed the other way: **a snare is the one instrument
whose own quietness is evidence against it**, because this drummer's soft strokes
on that drum are side-sticks and ghost notes that land in other lanes. Applying
the rule to every instrument at the floor scores **155** — worse than not having
it. `quantize.PHANTOM_FLOOR_INSTRUMENTS` is therefore one entry long, and a
module constant rather than a setting, so it cannot be widened from a manifest.

`sidestick` is excluded and that was measured, not assumed: adding it drops three
more hits of which only one is a phantom, and the score gets **worse** — 141
against 140. A rim click is 25–30 dB below the same drummer's snare, so the
velocity floor is where a *real* side-stick lives. It is a quiet instrument, not
a quiet stroke, and folding the two together is the obvious "simplification" that
costs real hits.

50 is **the floor plus slack, not the best score on this song.**
`scale_velocities` puts Manlio's floor at v45, so "at or below 50" means *at the
floor* — a boundary with a reason. 55 would also catch the v53 phantom at bar 19
beat 4.809 and score 139. Deliberately not taken: one drummer and one kit means
the number has to hold for the other ten songs of the album, and above the floor
it starts deleting strokes that carry a measured level.

It applies **only** where the section was skipped. A voted section already has a
better instrument than level, namely agreement.

The seven dropped hits, named: bars 18.2.667, 19.3.667, 19.4.496, 20.1, 63.4 and
64.4.667 are phantoms; **41.2.181 is real** and is the one this rule costs.

## Rule 3 — the hat pattern has to be declared, not detected

89 notes are a hat pattern the pipeline got wrong, 66 of them holes in a
continuous run. **It is not recoverable from this audio**, and that is measured:

* the **threshold sweep** — 0.55/auto is the best of twenty `consolidate`
  settings, at 132 errors over the eight reviewed sections against 144–162 for
  the alternatives, and lowering the threshold trades missing for extra one for
  one;
* the **hat-stem flux probe** — in `chorus-1` the hat stem separates hat from
  no-hat by 2.5× on a median of 0.001, where every other section separates by
  20–50×, because the crashes on beats 1 and 3 leave nothing in that stem to
  find;
* **occupancy** cannot even rank the two cases correctly: `chorus-1` is a
  continuous triplet run that reads **6 of 12** slots, and `chorus-2` is a
  genuine shuffle that reads **9**.

So it is declared: `sections[].hats`, taking `run`, `shuffle`, or a mask of `x`
and `.` one character per slot in a bar. Same register as `backbeat:` and
`voicing:` — arrangement structure, settled by ear once, never re-derived from
audio.

**One field, not two.** An earlier draft proposed a separate `backbeat_hat` for
the hat that `drop_hats_on_sidesticks` removes under a side-stick. Unnecessary:
verse-1's and verse-2's ground truth is a hat on all twelve triplet slots, so
`hats: run` covers the side-stick holes as a side effect.

What three declarations are worth, simulated in memory (the field is unset in
`song.yaml` and is Paolo's to fill in): `hats: run` on `chorus-1`, `verse-1` and
`verse-2` recovers **all 81** hat holes in those sections and takes the whole
song from **140 to 78** errors.

It costs 19 hats the review pass does not have, and where they are matters: 16 in
`chorus-1`, 3 in `verse-2`, almost all in the **partial bars at either end of a
section**. Bar 20 beat 3.333 is two slots after `verse-2` begins at 20.3; bars
39–40 are where `chorus-1` runs out at 40.3. The mask tiles whole bars, so a
section starting or ending mid-bar gets the pattern across the part of the bar it
owns, and whether the band really plays the run from the section's very first
slot is an ear question. That is a caution for filling the field in, not a reason
to round the spans to bar lines — Stage 6's docstring says why rounding is worse.

`rambass sections <song> --hats` prints the occupancy per section beside the
nearest keyword. It names the variant it measured and marks the sections too
short for `consolidate` to vote on, where every slot is played in one bar or two
and the share says very little. From `drums-consolidated.mid`:

```
    verse-1         [0,1,2,4,5,6,7,8,10,11]       xxx.xxxxx.xx  (run, missing slots 3, 9)
    verse-1-lift    [0,1,2,3,4,5,6,7,8,9,10,11]   xxxxxxxxxxxx  (run)
   ?break-1         [0,3,6,9]                     x..x..x..x..
    verse-2         [0,1,2,4,5,6,8,10,11]         xxx.xxx.x.xx  (run, missing slots 3, 7, 9)
    chorus-1        [0,3,5,6,9,11]                x..x.xx..x.x
    verse-3         [0,2,4,5,6,7,8,10,11]         x.x.xxxxx.xx  (run, missing slots 1, 3, 9)
    verse-3-lift    [0,3,5,6,9]                   x..x.xx..x..
    chorus-2        [0,1,3,5,6,7,9,10,11]         xx.x.xxx.xxx  (run, missing slots 2, 4, 8)
   ?closing-fill    [1,6]                         .x....x.....
```

`?` marks the unvoted sections. `break-1` and `closing-fill` are cases where the
pipeline currently has **more** than the truth, so they want a listen rather than
a keyword.

## Measured and rejected — a boundary hi-hat rule

Ten of the leftover notes are an open hat or a foot splash near a section change:
`hihat_open` at bars 13.4, 17.3, 24.2.667, 32.1, 44.2.667 and 54.3, and
`hihat_pedal` at 17.4, 39.4, 40.1 and 40.2. The obvious move is to copy
`restore.crash_candidates`, which makes exactly this argument for cymbals — what
separates a boundary crash from a wash is musical position, not spectrum.

**It does not transfer.** Two of the ten (24.2.667 and 44.2.667) sit **16 and 26
beats** from the nearest change, so no boundary rule reaches them at all. For the
other eight, every formulation tried:

| rule | candidates | right |
|---|---:|---:|
| the last hat within 1 beat of the start | 9 | 0 |
| the last hat within 2 beats | 14 | 4 |
| every hat within 1 beat | 14 | 0 |
| every hat within 2 beats | 43 | 5 |
| every hat within 3 beats | 69 | 7 |
| every hat within 2 beats, v ≥ 83 | 18 | 5 |

The best is 18 candidates for 5 right — 28% — and that velocity gate is fitted to
five hits: the boundary hats that really are open run v83–97 against v45–121 for
the 38 that are not, so the distributions overlap almost completely.
`CRASH_CANDIDATE_VELOCITY` had a 23 dB decay separation behind it *and* nine of
ten at v83+. There is no acoustic story here at all.

And the cost of shipping it is known rather than hypothetical.
`restore.NOTICEABLE` exists because the first Manlio ledger listed 204 items of
which about 170 were single hi-hats, burying the 6 crashes and 25 toms a listener
actually notices. An 18-item hi-hat checklist at 28% precision puts them back.

What is real is the **observation**, not the rule: eight of the ten are in the
last bar before a change, so that bar is worth a listen. A hat somebody hears
there is an ordinary `swap-hit` note in the review console, which already handles
it well.

## Placing the hits by the beat map (24 Dec 2026) -- every song

**Settled later the same day:** the map places every song (`drums.placement: own` keeps the old
way), and every hit is snapped onto the grid. Manlio's 47 below were taken apart: 4 are review
edits that lost their hit, most of the rest is the section vote tipping in theme-finale (one tom
from slot 5.38 to 5.0: 2 odd bars of 6 become 3) and in 34-40, stamped into every repetition. In
those bars the map sits closer to the slots than the old placement. Snapping the far hits moved
Manlio's own-placement score 3 -> 5. What follows is the record of the day's measurements.

`transcribe_parts` places hits with a reading of its own -- bar 1 out of
`practice/align.yaml`, `dewander` over 10 s windows, `best_anchor_shift`,
`parity_advice` -- while the warp stretches the original by the per-beat map.
Two readings of one question, and they disagree. With `drums.placement: map` in
song.yaml (or `--map` for one run) the map places every hit instead
(`placement.grid_clock`, the exact inverse of the warp's clock) and none of the
old corrections is applied on top. **It is off by default** because of the score
below; a usable map alone changes nobody's drums, and a plain re-transcription of
Manlio is byte-identical to the old placement (checked on the real stems). Measured on the server's stems (copies) with maps
refitted by `rambass align --fit` (303 beats on Manlio, 516 on Tutti In Fila),
transcribing the part stems both ways from the very same detections.

**The detector fires 31.6 ms early, by geometry.** Its flux is a 2048-sample
STFT stamped at the frame's centre; a log-flux frame hears an attack as it enters
the window, at `beats.ONSET_POINT` (0.84) of the frame. So (0.84 - 0.5) x 2048 /
22050 = 31.6 ms (`transcribe.ATTACK_LEAD`). Against the map's own onset detector
on the same part stems:

| median lead, ms | kick | snare | hi-hat | toms | cymbals |
|---|---:|---:|---:|---:|---:|
| Manlio | 32.3 | 28.6 | 29.9 | 22.9 | 26.1 |
| Tutti In Fila | 29.0 | 29.4 | 25.1 | 23.7 | 26.4 |

This is what the old `best_anchor_shift` kept absorbing (+27 ms on Manlio, +24 on
Tutti In Fila). Placed through the map *without* moving the detections, the part
sat a steady 31.8 ms ahead of the stretched original. So each detection is moved
to its attack on the map's own envelope of its part stem (`placement.attacks`, within
20 ms of the lead), and that is what is placed and kept.

**The gauge** (stretched original drums against the part's kick and snare,
median / p90 / signed, ms; the flux detector, through the rendered warp):

| | old placement | by the map |
|---|---|---|
| Manlio, unquantised part | 20.8 / 52.5 / +1.8 | **6.8 / 11.8 / -1.1** |
| Manlio, finished part (`drums-restored`) | 9.9 / 26.9 / +1.4 | 9.6 / 25.0 / +1.3 |
| Tutti In Fila, unquantised part | 19.9 / 61.0 / -2.9 | **7.8 / 11.0 / -2.0** |
| Tutti In Fila, finished part (`drums-quantized`) | 12.8 / 55.8 / -6.5 | 10.5 / 26.0 / -6.4 |

**The 15 ms p90 target is missed by the part that ships, on both songs**, and
the unquantised Manlio result depends on the detector. The flux detector above is
the family `placement.attacks` snapped every hit to, so it is not independent.
The review's time-domain steepest-rise detector, through the rendered warp, reads
the unquantised part 22.9 / 48.5 -> **7.2 / 23.0** on Manlio and 19.9 / 50.9 ->
7.3 / 13.2 on Tutti In Fila. A second time-domain detector written for this
(steepest 5 ms rise of a 2 ms peak envelope, 9 dB), through the map's clock
rather than the rendered warp so WSOLA's own transient shift is out of it, reads
Manlio 3.6 / 15.9 and Tutti In Fila 3.5 / 5.7. The direction is confirmed by
both; Manlio's 11.8 ms p90 is not.

The finished part cannot reach a 15 ms p90: quantising takes the groove out and
the warp keeps it (lam 1). Every grid beat against the stretched original is 9.5
/ 25.1 ms on Manlio and 8.9 / 22.3 on Tutti In Fila -- the floor for any part on
the grid -- and the anchors sit 7.6 / 19.3 and 5.8 / 13.8 ms off the smoothed path.
That is a reason for the miss, not a pass, **and it is the whole reason only on Manlio.**
Through the map's own clock (kick+snare part-stem onsets, refit map, the review of 1c4034b's
method) every grid beat sits 7.2 / 18.7 on Manlio and 5.8 / 16.0 on Tutti In Fila (the review read
7.2 / 19.6 and 5.3 / 13.7 with its onset set). By slot of the map-placed quantised part:

| median / p90 (signed) ms | grid beats | part | on the beat | 2nd slot | 3rd slot | 4th slot |
|---|---|---|---|---|---|---|
| Manlio (triplets) | 7.2 / 18.7 | 6.7 / 19.0 | 6.8 / 18.9 | 0.4 / 18.4 | 6.7 / 21.2 (-1.9) | |
| Tutti In Fila (16ths) | 5.8 / 16.0 | 7.4 / 23.2 | 5.7 / 15.8 | 10.8 / 35.8 (-6.6) | 7.1 / 21.6 (-4.9) | 13.7 / 30.7 (-13.7) |

The on-beat hits sit at the floor on both songs. Tutti In Fila's extra is its sixteenths, all
played ahead of an even division of the beat, the `a` by 13.7 ms; the worst tenth of the part's
kick and snare sat 0.2 ms from the stem onset before `drums clean` moved them a median 26.4 ms onto
the slot. That is the drummer's feel *inside* the beat: a map with an anchor per beat cannot carry
it and the fixed, even grid takes it out on purpose (the settled metronomic decision). Not a
placement fault and not something to tune in the map; a swung 16th grid would be a new
arrangement decision, not attempted. The placement's own grid check went up too: kick and snare on a beat 63% against
41% (10.5x chance against 6.8x) on Manlio, 47% against 34% on Tutti In Fila.

**The review score got worse, and that is why this is opt-in.** The harness
of this file (class at grid slot, whole song) against `drums-restored.mid`, the
same chain the site builds (`drums clean`, `consolidate`, `restore` defaults).
The review of d88bff0 re-ran it independently and read the old placement 313 /
168 / 3 (this run's baseline below read 315 / 170 / 5) and the map's 332 / 211 /
47 exactly:

| errors | quantised | consolidated | restored |
|---|---:|---:|---:|
| old placement | 315 | 170 | 5 |
| by the map | 332 | 211 | 47 |
| old placement moved -10 ms | 321 | 202 | 38 |
| old placement moved +10 ms | 317 | 179 | 19 |
| old placement moved +/-20 ms | 326 / 324 | 187 / 203 | 25 / 40 |
| old placement, 10 ms random jitter | 317-319 | 178-179 | 14-16 |

Moving the old placement by 10 ms -- no new information at all -- costs up to 32
consolidated errors. That is a reason to doubt the scorer on this question, not a
result for the map: the task was that the new placement must not make Manlio
worse, and by the only scorer there is, it does. The ground truth is the old placement's own output plus
Paolo's edits, so this scorer measures closeness to the old placement at this
resolution, and consolidate's per-slot votes turn a coin-flip hit near the middle
of a triplet slot into six bars of difference (the map's `theme-finale` stamps a
tom where the old one stamped a hat at beat 2.667, bars 67-77). At the quantised
level the two placements differ in 12 and 15 slots out of ~1100. Six of the 17
extra quantised errors are **bar 78**, and the first diagnosis written here
("the map has no beat after 77.1, both extrapolate") was **wrong**: the map had
78.1 and 78.2. They were on the wrong notes. The band rallentandos into the stop
(beat offsets .70, .76, .77, .80, .84 s) under a sextuplet fill, the fitter's
median-of-eight prediction lagged that, and its preference for the centre of the
search took the quieter note one sextuplet *before* each beat: 77.4 at 307.640
(rejected afterwards, -79 ms leave-one-out) instead of 307.795, 78.1 at 308.656
instead of 308.837, 78.2 on a fill kick at 309.647 instead of the final accented
snare (v119) at 309.823 -- so the map put that snare at 78.2.185, quantised to
78.2.333, where the old placement had 78.2.108. A fitter fault, shared with the
warp. Fixed in `beats.find_beats`: a peak is favoured by the nearest of two
centres, the median prediction and the offset of the beat right before when it
was found (never across a gap). Now 77.4 = 307.795, 78.1 = 308.837, 78.2 =
309.823, and the accent lands at 78.1.990. It barely moves the score -- **331 /
210 / 47** by the refitted map -- so bar 78 was not what made it worse.

| refit with the second centre | anchors | moved | gauge, map-placed quantised part, flux / time-domain (median / p90 ms) |
|---|---:|---:|---|
| Manlio | 303 -> 303 | 5, +77.4, -5.3 | 6.7/22.2 -> 6.4/19.6 ; 8.3/28.1 -> 8.1/25.7 |
| Tutti In Fila | 516 -> 521 | 7, +5 | 7.1/23.0 -> 6.8/22.3 ; 9.4/26.3 -> 9.2/25.6 |

(That gauge maps the stem's kick+snare onsets through each map's clock onto the
grid rather than rendering a warp per variant.) Alternatives tried on the same
two songs and rejected: a flat search weight (fixes bar 78, but 15 rejections
against 4 on Manlio and 31 against 11 on Tutti In Fila); twice the spread (p90
+1.7 ms on Tutti In Fila); `MEMORY` 3 or 4 (fixes bar 78, but 5 loses Tutti In
Fila by ~140 ms for seventy bars -- the tracker is chaotic in that knob, so any
value would be tuned to one song).

**"On the grid" means within `drums clean`'s tolerance.** A hit more than 0.35
of a step from a grid line is left where it was played, and a few hand additions
are off the triplet grid on purpose. Off the 1/3 grid by more than 1 ms: Manlio
quantised 83 of 1,109 hits placed its own way, 95 of 1,110 by the refit map; restored
40 of 1,126 and 52 of 1,136 (up to 20.8 ms off even a 1/24 grid either way: 80 and 93
quantised, 25 and 36 restored); Tutti In Fila quantised 267 of 1,829 -> 33 of 1,826,
restored 0 both ways. **The map adds 12 off-grid hits on Manlio** (the earlier 88 / 45
were the map before the fitter fix); on Tutti In Fila it takes 234 away.

**Per song, the recommendation** (Paolo decides; `drums.placement: map` in the server's
song.yaml): Tutti In Fila by the map -- no review to lose, quantised 8.8 / 46.9 -> 7.4 /
23.2 ms through the clock (Manlio 7.5 / 21.1 -> 6.7 / 19.0), 267 -> 33 off the grid; Manlio its own way until a map-placed
part has been reviewed.

Settled: `ATTACK_LEAD` is derived, and the fitter's second centre. **Open**:
whether the map should place the hits. It stays opt-in (`drums.placement: map`)
until Manlio has been reviewed against a part placed this way and re-scored;
whether to put `dewander`/`best_anchor_shift`/`parity_advice` back on top of the
map is part of that same open question, not a closed one.

## Do not try these again

Each was measured. The numbers are above or in the named function's docstring.

* **Do not retune `consolidate.threshold` or `unit_bars`.** Twenty settings were
  swept; the shipping 0.55/auto is the best of them.
* **Do not lower the hi-hat detection delta** to recover the missing hats.
  `transcribe.bands_with_hat_delta` records that the marginal strokes arrive at
  about half the precision of the ones already found.
* **Do not add an audio pass that re-interrogates the empty grid slots.** The
  hat-stem flux probe above is that idea, and in `chorus-1` there is nothing in
  the stem to find.
* **Do not fill hat holes wherever occupancy looks high.** At ≥ 9 of 12 slots it
  is 47% precise — 88 hats added, 47 phantom. The only safe threshold is ≥ 10 of
  12, which fires on `verse-1` alone and is subsumed by `hats: run`. If it is
  ever wanted as a belt-and-braces default it must be ≥ 10 and off by default.
* **Do not add acoustic tom-pitch classification.** The fundamental of the toms
  stem at the declared `tom_low`, `tom_low_mid` and `tom_mid` hits is a median of
  106.7 Hz for all three, and the 53 Hz readings are bass bleed rather than a
  floor tom.
* **Do not try to detect crash vs open hat, or `crash` vs `crash_2`,
  spectrally.** Four attempts are on record in `transcribe.split_cymbal_runs` and
  `restore.crash_candidates`.
* **Do not build a boundary hi-hat candidate rule.** The table above.
* **Do not tune `ATTACK_LEAD`**: it is the window geometry. See "Placing the
  hits by the beat map".
* **Do not tune the beat fitter's `MEMORY` to repair a passage.** 3, 4 and 5
  were tried; 5 lost Tutti In Fila by ~140 ms for seventy bars.
* **Do not make `drop_hats_on_sidesticks` stop dropping.** The phantom v122
  accent it removes is real; `hats:` puts the hat back afterwards, deliberately,
  at a velocity somebody chose.

## Divergences from the plan this run was given

The plan in hand carried a few figures that did not reproduce. Recorded so the
next reader trusts the tests over the prose:

* The plan's `stop_beats` sweep gave 24/10/14 at 0.5 and 22/10/12 at 1.0, where
  measurement gives 29/10/19 and 27/10/17. The decisive rows (1.25 and 2.0 at
  11/10/1) reproduce exactly, and so does the conclusion — below 1.25 is worse
  than off — but the plan's table understated how much worse.
* The plan's velocity-floor table gave 10 `hihat_closed` hits where measurement
  gives 11. Every other row, and every phantom count, reproduces exactly.
* The plan expected `hat_candidates` to ship. It does not; see above.
* The plan described the scorer's matching as "tolerance 60 ms". Taken literally
  that scores 163, not the 154 the plan pins as the baseline; the grid-slot form
  reproduces 154 exactly and is what the harness uses.
* The plan's `sections --hats` expected output matched for `verse-1`, `verse-2`,
  `chorus-1` and `verse-3-lift` and differed for `break-1` and `closing-fill` —
  the two sections too short to vote on, where occupancy is a poor summary and
  the output now says so.
