# The gig player: plan

One app on a mini PC on stage plays the whole show: sound, LED wall, teleprompter and pedal
changes. The guitarist's GX-100 starts each song. The player is not built yet. This page says what
has to exist, in what order, and what is still unknown.

It replaces the verdict in [live-playback.md](live-playback.md) ("one Reaper session") for the gig
itself. The show session stays as the **backup**, and the rule under it stays too: at the gig
nothing is computed that could have been rendered before.

## The rig

```
                     +-- L/R jacks --> stereo DI --> PA desk --> floor wedges
 mini PC (player) ---+-- HDMI 1 ----> LED wall processor
                     +-- HDMI 2 ----> teleprompter screen, facing the band
                     +-- USB <------> GX-100   (patch changes out, footswitch in)
```

The 2023 rider had the same sound path: one sound card, two jacks, a stereo DI, wedges and no
in-ears. What follows from **one L/R pair**:

* **There is no private click.** Whatever leaves the PC is in the PA. The sticks count-in may be
  heard (already settled); the click may not.
* **So the teleprompter is the click.** It shows the count-in, a beat light, the section, and the
  bars left until the next one. That matters most where there are no drums: in Tutti In Fila they
  enter at bar 7.
* **One finished stereo file per song**, drums and backing together (decided 2026-12-27: the sound
  card has one stereo output). Nobody can turn the drums up at the gig, so that balance is settled in
  the rehearsals. The player only has a level per song.

A mini PC has **no battery**. The laptop runbook could survive a pulled plug; this cannot. A small
UPS is part of the rig, not an extra.

## What the player does

| moment | sound | LED wall | teleprompter | pedal |
|---|---|---|---|---|
| waiting | silence | next song's title card | next title, first lines, READY | first sound of the next song |
| tap | count-in, then the song | lyric video | count, words, beat light, bars left | changes sent on time |
| song ends | stops by itself | next title card | next title | first sound of the next song |

Footswitch, one control message on one channel, everything else from the pedal ignored:

| gesture | waiting | playing |
|---|---|---|
| tap | start the next song | **ignored**, so a stray foot cannot stop a song |
| hold 2 s | previous / choose a song | fade out and stop |
| double tap | play the last song again | ignored |

A small keyboard does the same things if the pedal or its cable dies.

The running order needs three things it cannot say today (`Setlist.load` drops extra keys):

* **run on**: Intro Vibratore goes straight into La Vera Storia with no stop.
* **play again**: La Ragazza's finale repeats for as long as it works. In 2023 this was a separate
  "BIS" project.
* **no playback**: the two a cappella songs show a card and the words, and a tap moves on.

## How it never stops

1. **Songs are in memory before they are needed**: the current one and the next, decoded. About
   100 MB per stereo file for a song of four and a half minutes. No disk, Drive or network during a
   song.
2. **Each song is handed to the audio engine whole.** The app is not in the loop while it plays.
3. **Sound, wall, teleprompter are separate processes.** A crashed one restarts and rejoins at the
   right place.
4. **Sound is the clock.** The screens follow it and are corrected; sound is never adjusted to them.
5. **The teleprompter is drawn live** from `lyrics.srt`, not played as a video, so there is only one
   video to decode. The wall can draw lyrics the same way for a song that has no video.
6. **Preflight**: every file opened and checksummed, sound card, both screens and pedal found.
   Anything missing is named before doors, not in song 14.

### Why Electron

Chromium's audio runs on its own native thread, it can drive two full-screen windows, it speaks
MIDI, and the site's lyric code (`web/lib/cues.js`, `web/editors/lyrics-stage.js`) is already
JavaScript. Python would put its interpreter in the audio path.

Tested 2026-12-27 with a throwaway app, Electron 45, 1080p30 video in the second window:

| fault, while a song played | sound |
|---|---|
| audio window's own code frozen for 8 s | no effect |
| LED wall process killed | no effect; the picture came back by itself |
| supervising process blocked for 5 s | no effect |

1,807,291 samples checked, **0 discontinuities**. The picture followed the sound with a median error
of 14-54 ms and p95 of 105-165 ms, with a crude follower and video decoded on the CPU.

**What that does not prove:** it ran on Linux with no sound card. The real driver, Windows, the
graphics chip and two real screens are the bench test below.

## The show package

The player never reads song folders. `rambass show build gig` (and the site's Show page) makes one
folder with everything, and the player plays that folder:

```
show/  show.json   order, run-on flags, tempo and beats, sections, cues, pedal events, checksums
       media/      one folder per song: sound, wall video or card
```

* Bars become seconds **here**, through `Timeline`, and nowhere in the player. Changing a tempo
  means building the package again.
* All sound is converted once to the sound card's rate and matched in loudness. The 2023 projects
  are at 44.1 kHz, and ForMayGrana's had a saturator and a limiter on Reaper's master, live. Without
  them the bases will not sound as they did, so that treatment has to be rendered in.
* The export in `hosted/show.py` already collects these files, so this extends it.

## What is missing, honestly

**The player is not the long job. The backing tracks are.** Of 28 songs:

| | songs | sound |
|---|---:|---|
| a cappella | 2 | nothing to make |
| INTRO | 1 | the album track |
| 2023 bases | 7 | exist, most with small mix notes. 4 are on the site; Itturfiatrugoy, La Ragazza and Diversamente Giovani still have to be sent |
| Diversamente Giovani, no base | 6 | **to mix** in the album session |
| Tutti in Fila | 7 | **to make**; drums are well along on Manlio and Tutti In Fila |
| covers | 5 | **to make**, nothing exists |

So **18 of 28 have no backing track.** The same 18 have no lyric video, which matters less if the
wall draws lyrics live. The manifests in this repo list no pedal changes for any song; the 2023
projects hold them for the songs played then (`rambass reaper import`).

## Order of work

**A. Bench test, on the real mini PC, before building on it.** Each is a yes or no:

1. A GX-100 footswitch sends a CC over USB, on press **and** release (hold needs both).
2. The same switch works in every memory used. If assigns are stored per memory, each needs it.
3. The PC's patch changes do not come back as messages (`MIDI IN THRU` and `USB IN THRU` off).
4. Two screens at once, full screen, and what happens when one is unplugged.
5. The sound card plays for an hour with no gap, with video on the wall.

**B. Per-song Reaper projects.** Built (see [reaper.md](reaper.md)). First, because they serve the 18 tracks: one project
per song in the Drive folder, kept up to date by the site. The teleprompter is drawn by the player
and has no track there.

**C. Player, first version.** Package, sound, stop at the end, tap to start. The four songs on the
site are enough to play a real mini set.

**D. Both screens and the pedal.** Wall, teleprompter, patch changes, a delay setting per screen
(LED processors add their own).

**E. Hardening.** Start at power-on, Windows sounds, updates, sleep and notifications off, faults
provoked on purpose, the whole set played twice.

**F. Backup.** The Reaper show session on a second machine: fixed to stop after each song (today
`play_next` runs on into the next one), with the drums on their own track.

**G. Rehearsals with the rig**, for a gig in September 2027, then freeze: no change to the player in the last week.

B and C-E do not wait for each other. The 18 tracks run alongside all of it, and each finished one
simply appears in the next package.

## Done means

* The whole set, in one sitting, on the mini PC, twice, with no gap and no keyboard.
* Mid-song, each in turn: unplug the wall, unplug the teleprompter, unplug the pedal, kill the wall
  process. The music does not notice, and each comes back when reconnected.
* Cut the mains for 30 seconds: the UPS holds.
* From power button to READY without anybody touching anything else.

## To buy or check

Two video outputs on the mini PC; a USB sound card with balanced outputs (not the headphone jack:
hum and Windows sounds); a UPS; an HDMI dummy/EDID keeper for the wall line, so Windows does not
rearrange the screens when the wall is switched off; a small wireless keyboard. From the LED wall
supplier: input type, cable length from the stage, and pixel size, which is often not 16:9.
