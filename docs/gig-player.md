# Ramba Player

A Windows program for the mini PC on stage. It plays the whole show: sound, LED wall, teleprompter
and the patch changes of the GX-100, and the guitarist's footswitch starts each song. The code is in
`player/` (Electron). It never needs the network: a show is one file made by the site.

It replaces the verdict in [live-playback.md](live-playback.md) ("one Reaper session") for the gig
itself. The show session in Reaper stays as the **backup**.

## Using it

1. **Install it.** GitHub, Actions, the newest green "Player" run, `Ramba-Player-Setup`. Windows
   says it does not know the publisher (the program is not signed): More info, Run anyway.
2. **Get the show.** On the site: Show, "Download for the player". Open that file in the player. It
   is copied and every file is checked against its checksum. The first time it also listens to all
   songs once, to give them the same loudness.
3. **Choose** the sound card, the two screens and the pedal, and press the footswitch once so it is
   learned. The page says in words what still stands between you and the gig.
4. **Get it ready for the gig.** See below.
5. **Start the show.**

| | waiting | while a song plays |
|---|---|---|
| tap the footswitch | start the song | **nothing**, so a stray foot cannot stop the band |
| hold it 1.5 s | back to the song before | fade out, and wait at the same song |
| Space, Enter, Page Down | start the song | nothing |
| arrows | choose a song | nothing |
| hold Esc 1.5 s | leave the show | fade out |
| B | LED wall black, and back | the same |

Songs marked **run on** in the setlist go into the next one without a stop. The songs that are only
sung show their words, and a tap moves on.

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

## The count-in

It is heard by everybody, so it is part of the show. Until the band makes its own, every song gets
plain sticks, made from its tempo and its number of count-in bars. For a funny one, build it on the
COUNT-IN track of the song's Reaper project and upload it as the song's count-in
([reaper.md](reaper.md)). A film for the wall runs from the first click too, so a joke can go with
pictures. The teleprompter always counts with big digits, in time with the sound, in case the
count-in is too quiet to hear.

The player plays the first of these a song has:

1. `render/final.*`: the final bounce, count-in included, from the first click;
2. the backing track, with `render/count-in.*` in front of it;
3. the backing track, with sticks in front of it. "Count-in volume" sets how loud.

## The prerequisites check

"Run the prerequisites check", under This computer. It takes about half a minute, changes nothing, and
is for the gig: while trying things out it is not needed, nothing runs by itself and the show starts
without it. It looks at

* everything gig mode sets (below), and whether Windows waits to restart;
* **every program that runs**. Named are: any that works hard (over 3 % of the processor or 5 MB a
  second), Windows' own included; known trouble (remote control, other virus scanners, sync, updaters,
  game shops, messages, browsers, VPNs, "clean-up" and lights programs); and anything that is not part
  of Windows and not a helper of a part of the computer;
* **the drivers**: a bad one takes time no program can give back, and that is what makes sound crackle.

Next to each program: "Close it" (one with a window is asked, so no work is lost) or "This one is
fine", which it remembers, until that program works hard. The rules are in `player/lib/processes.js`.
Run it again after "Get it ready for the gig", with everything plugged in that will be plugged in.

## Gig mode: keeping Windows quiet

"Get it ready for the gig" (`player/windows/gigmode.ps1`) writes down how everything was, changes it,
and "Put everything back" restores it. Windows asks once for permission.

| | |
|---|---|
| sleep | a power plan of its own: no sleep, screens on, USB and disk never save power, the power button does nothing |
| updates | Windows Update, the Store, Edge, Chrome and Adobe stopped, and unable to start |
| indexing, clean-up | search indexing, SysMain, telemetry, defragmenting, automatic maintenance |
| virus scanner | **stays on**; it starts no scan by itself, and leaves the show files alone |
| notifications, pop-ups, sounds | off, with tips, "finish setting up", error windows, sticky keys, screen saver |
| network | switched off, unless "Leave the network on" is ticked |
| other programs | OneDrive, Drive, Teams and the like are closed; Reaper and browsers are only named |

It checks but cannot fix: a restart Windows is waiting for, running on battery, a full disk. It never
runs while a song plays. Do it the day before, restart once, and run the check again.

By hand, once: a UPS, "Restore on AC power loss" in the BIOS, signing in without a password, "Go
straight to the show when this computer starts", tape on every cable.

## How it never stops

* **The song is in memory before it is needed**, with the one before and the one after. It is
  handed to the sound card whole, so nothing else in the program can interrupt it.
* **Sound, wall and teleprompter are separate processes.** One that dies comes back by itself at the
  right place. If the whole program dies, a second small one (`watchdog.js`) starts it again and the
  song goes on where the band is by then. After more than 45 seconds it waits at that song instead:
  coming in by surprise is worse than silence.
* **A sound card, screen or pedal that is unplugged** is named on the teleprompter, and used again
  when it is back. The other parts go on.
* **Sound is the clock.** The screens follow what is heard.
* Its diary is `%APPDATA%\Ramba Player\log.txt`.

### What has been tried, and what has not

`npm run e2e` plays a small show and kills things on purpose: wall, teleprompter, sound, and the
whole program. The workflow `.github/workflows/player.yml` does the same on a real Windows, turns gig
mode on and off and compares Windows before and after, and builds and installs the installer.

An earlier test app checked 1.8 million samples while its windows were frozen and killed: no gap. That
was on Linux without a sound card.

**Not tried yet, because it needs the real things: the sound card, two screens, the GX-100, and the
mini PC itself.** Each of these is a yes or no, before the first rehearsal:

1. The footswitch sends a message over USB when pressed **and** when let go (holding needs both), in
   every memory of the pedal that is used.
2. Patch changes reach the pedal and do not come back (`MIDI IN THRU`, `USB IN THRU` off).
3. The two screens, and pulling each cable during a song.
4. The sound card pulled out and put back during a song.
5. The whole set in one sitting, twice, without a gap.
6. The mains cut for 30 seconds: the UPS holds. Then without the UPS: does it come back by itself?

After the last rehearsal nothing changes any more: not the player, not Windows, only the show file.

## The show file

`<setlist>.rambashow` is a zip without compression, made by `hosted/gigfile.py`:

```
show.json   the order, and per song: tempo, beats, sections, words, pedal changes, files
media/      per song: backing.*, count.*, card.*, video.*
```

**Bars become seconds here**, through `Timeline`, and nowhere in the player. Seconds count from the
first click. So a changed tempo, count-in or text needs a new download, and nothing else. A file says
with `at` where it starts.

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

## To buy or check

Two video outputs on the mini PC; a USB sound card with balanced outputs (not the headphone jack:
hum and Windows sounds); a UPS; an HDMI dummy/EDID keeper for the wall line, so Windows does not
rearrange the screens when the wall is switched off; a small wireless keyboard. From the LED wall
supplier: input type, cable length from the stage, and pixel size, which is often not 16:9.
