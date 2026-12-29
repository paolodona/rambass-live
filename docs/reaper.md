# Reaper

## One project per song, made by the site

Every song gets one by itself, backing track or not, holding whatever the song has so far (empty
tracks included, so a backing track can be made in it). It appears in Drive
as `Songs/<nn Title>/Reaper/<slug>.RPP`; open it from there with a double click. Nothing to
run, and no Reaper needed to make it (`src/rambass/rpp.py`, `hosted/reaper_jobs.py`).

There is **one file per song, always the same one**. The site keeps it up to
date by itself:

| changes on the site or in Drive | in the project |
|---|---|
| the drum part | the notes on DRUMS MIDI |
| an audio file added to `render/` | a track of its own, from bar 1. Taken away, the track goes, unless it has plugins or items of yours |
| an audio file dropped in Drive's `Audio` folder | the same, but muted (unless its name has the word "base") |
| the finished stereo mix | BOUNCE (finished mix), muted when the song has its own drums, or you would hear them twice |
| the album stretched onto the grid, or its key | three muted tracks: ALBUM band (no drums), ALBUM drums and ALBUM full mix. The band and the full mix are moved to the gig's pitch by Reaper, the drums never. Unmute the band alone to hear the new drums with it. Nothing off the grid is in the project: the recording as released is the file in Drive's Audio folder |
| sections | a marker and a region each, numbered like Reaper's ruler |
| tempo, count-in, video, pedal changes | follow |

**Yours, and never touched:** plugins, volumes, mutes, routing, track names, recordings, your own
tracks, items and markers, and a trim or fade on one of the site's items while its file is the same.

* Put your own work on your own tracks. An item of the site that you delete or move off its track
  comes back at the next update; mute it instead.
* Notes changed by hand on DRUMS MIDI last only until the drum part changes. Changes that must stay
  go in the drum part. **To fine-tune in Reaper** (fills, feel), copy the DRUMS MIDI item to a track
  of your own first, work on the copy and mute the site's: your tracks are never touched. Corrections
  made on the site after that do not reach your copy.
* A choked cymbal is the cymbal's note followed by aftertouch on it (let go straight after), which
  is what an e-drum kit sends. Keep those two events if you move the hit.
* A take recorded onto one of the site's items stays, and so does an item cropped to such a take.
  A trim or a move of a site item is reset when its file, name, place or pitch changes.
* In a project with sends or folders no track changes place: new tracks of the site go at the end,
  and ones it no longer wants are emptied rather than removed.
* The tempo is the song's: a tempo or tempo map changed in Reaper is written over.
* If the project is open in Reaper while the site updates it, open it again to see what is new. If
  you save first nothing is lost: the site takes your version and puts its side in again.
* A project of the same name that somebody made by hand is never changed.

How it tells the two apart: every track, item and marker of the site has an id starting with
`52414D42`, and the id of a take or marker also holds a digest of what the site put there. The lines
written are those of the band's own projects, saved by Reaper 6.82. A song that changes tempo on the
way is refused for now, and an a cappella song needs none.

The rest of this page is the older route through a script. It is still how the whole-show project is
made.

## The script route

`rambass reaper
build` emits a small tab-separated **build script** (`.rbs`) and a ReaScript
executes it through Reaper's own API — so the project is always a valid Reaper
project, and the Lua is short enough to adjust on gig day.

## Building a song project

```
rambass reaper build 04-titolo
```

writes `reaper/build/<album>-<slug>.rbs`. Then, in Reaper:

1. **File > New Project**
2. **Actions > Show action list…**
3. Filter for `reascript` and pick
   **ReaScript: Run ReaScript (EEL2 or Lua)…** — there is no "Load" action in
   Reaper 7; that was the Reaper 6 name
4. **Run**, choose `reaper/scripts/rambass_build_song.lua`, and then pick the
   `.rbs` file when the script asks for it

**Re-run it whenever the `.rbs` changes** — a re-transcribed drum part, a
corrected anchor, a new tempo. Running it again on a project it built replaces
what it generated and *keeps what you set up*: the drum VST on DRUMS MIDI, your
levels, mutes and routing all survive, while items, the tempo map and the markers
are rebuilt. Tracks you added yourself are never touched, because it only clears
tracks it owns (tagged `P_EXT:rambass`).

Verified from outside rather than assumed: building twice in one session gives 10
tracks with one item each, not 20.

Mute state is yours after the first build — if you unmute CLICK to work against
it, a rebuild leaves it unmuted.

You get:

| track | contents |
|---|---|
| COUNT-IN | the count-in, at 0. Plain sticks (`render/sticks.wav`) that follow the song's bars and tempo, until the band makes its own: build it on this track, render it from 0 and upload it as the song's count-in (`render/count-in.*`), which then takes the place of the sticks. Heard at the gig |
| BACKING | the finished base, starting after the count-in |
| CLICK | `render/click.wav` — the song click. **Muted on build**; rehearsal and overdubs only |
| DRUMS MIDI | the quantised drum MIDI — put your drum VST here |
| ALBUM band (no drums) / drums / full mix | the album stretched onto the grid (`rambass align --warp`), muted; empty until it is |
| GX-100 MIDI | the patch-change MIDI — route its output to the pedalboard |

plus the tempo map, a marker and a region per section, a `BAR 1` marker, and a
marker at every patch change.

## Where bar 1 is

The tempo starts at **time zero**, not at bar 1, so the count-in is in tempo
too. That means:

* Reaper bar 1 = the first count-in bar
* musical bar 1 = Reaper bar (`count_in.bars` + 1) — bar 3 with the default
  two-bar count-in

The `BAR 1` marker is there so you never have to do that arithmetic. Everything
`rambass` generates already agrees on this convention; if you move items by hand,
keep them lined up with that marker.

## Save it as your own project

The `.rbs` and the generated project are disposable — `reaper/build/` and
`songs/**/reaper/` are gitignored. Once built, **Save As** into the song folder
and work there. Regenerating is for when the tempo or the arrangement changes,
and then you rebuild rather than patching the old project.

## Setting up the drum VST

Load your kit on **DRUMS MIDI**. Whatever it is, check that:

* it is receiving on the channel your drum map declares (10 for GM);
* its own mapping matches `config/drum-maps/<map>.yaml` — send a single kick and
  watch which pad lights up before you trust a whole song;
* the kit's own quantise/humanise features are **off**, or they will fight the
  quantising already done in the MIDI.

## Rendering the backing track

Render the **DRUMS MIDI track alone** — not the click, not the count-in — to
`songs/<album>/<slug>/render/<slug>.wav`. That filename is what `rambass reaper
setlist` looks for when assembling the whole-show project, and what `rambass
video render --with-audio` muxes in.

Render **from the `BAR 1` marker, not from 0:00**: `reaper.py` places the base at
`timeline.count_in_seconds`, so a rendered file that already contains the
count-in is offset by the count-in twice. If the drum part has a pickup before
bar 1, it falls inside the count-in and gets cut — decide that deliberately
rather than discovering it at a rehearsal.

The count-in and the click are two separate stems and are never mixed into the
base — see [live-playback.md](live-playback.md#count-in-and-click-two-stems-never-in-the-base).
Render the backing track from BACKING alone; COUNT-IN and CLICK stay as their own
files so they can be muted independently.

## Whole-show project

Per-song projects are for *making* the songs; this one is for *playing* them, and
the two never mix — see
[live-playback.md](live-playback.md#two-kinds-of-reaper-session-and-the-line-between-them)
for the split, the files each song must produce, and the anti-stutter
checklist.

```
rambass reaper setlist gig
```

One project, one region per song in running order, each rendered backing track
placed on a single `BACKING` track. This is the project you actually open at the
gig.

## Live transport control

`reaper/scripts/rambass_transport.lua` gives three actions:

| ACTION | what it does |
|---|---|
| `play_next` | stop, jump to the start of the next region, play |
| `play_again` | back to the start of the current region, play |
| `stop_panic` | stop and send all-notes-off everywhere |

Reaper identifies a script by its filename, so **save one copy per action** —
`rambass_next.lua`, `rambass_again.lua`, `rambass_panic.lua` — and edit the
`ACTION` line at the top of each. Load each as its own action, then bind it:
**Actions > Show action list**, select the script, and either **Add…** under
Shortcuts or use the **MIDI learn** button and step on the footswitch.

Because the GX-100 transmits program change and CC on its TX channel (see
docs/gx100.md), the pedalboard itself can drive these — no extra footswitch
needed. Decide in advance whether the pedal is the master (it drives Reaper) or
the slave (Reaper drives it); doing both at once is how you get feedback loops
and mysterious patch changes mid-song.

## Before the gig

* Reaper: **Options > Preferences > Audio > Close audio device when stopped** →
  **off**. A device that re-opens between songs will eventually not re-open.
* Turn off every autosave, backup and "check for updates" prompt.
* Test the whole set once, start to finish, on the actual gig laptop, with the
  actual interface, on battery.

## The final bounce for the gig

There is no click in anybody's ears at the gig, so the count-in is part of the show. When a song is
finished, render the whole project from 0 (count-in, drums and backing, without CLICK and the ALBUM tracks)
to one stereo file, and put it in the song's Audio folder in Google Drive as `final.wav`. The player
on stage then plays that file alone. Until there is one, it plays the backing track with the count-in
in front. After a change to the drums, the backing or the count-in, bounce it again: nothing can see
from the outside that a bounce is behind.
