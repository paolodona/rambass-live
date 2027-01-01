# Ramba Player

A Windows program for the mini PC on stage. It plays the whole show: sound, LED wall, teleprompter
and the patch changes of the GX-100, and the guitarist's footswitch starts each song. The code is in
`player/` (Electron). It never uses the network itself: a show comes from the site through the
folder Google Drive syncs, or as one file.

It replaces the verdict in [live-playback.md](live-playback.md) ("one Reaper session") for the gig
itself. The show session in Reaper stays as the **backup**.

## Using it

1. **Install it.** GitHub, Actions, the newest green "Player" run, `Ramba-Player-Setup`. Windows
   says it does not know the publisher (the program is not signed): More info, Run anyway.
2. **Get the show.** With Google Drive on the computer there is nothing to do: the player takes it
   from the folder "Rambass Live" (see below). Without Drive: on the site, Show, "Download for the
   player", and open that file in the player. Either way every file is checked against its checksum,
   and the first time the player listens to all songs once, to give them the same loudness.
3. **Choose** the sound card, the two screens and the pedal, and press the footswitch once so it is
   learned. The page says in words what still stands between you and the gig.
4. **Get it ready for the gig.** See below.
5. **Start the show.**

The window has a menu on the left, and the header with "Start the show" stays on every screen:

| screen | what is there |
|---|---|
| **Set list** | the songs, their volume, "Start here" |
| **Shows** | open a show, an earlier one, Google Drive, "Keep the show as it is" |
| **Setup** | sound card, the two screens, the pedal and footswitch |
| **Gig check** | the prerequisites check, programs that could disturb, gig mode |
| **Player** | the version, and a newer one |

A number beside a screen counts what is to put right there (red), or else what to look at (amber).

| | waiting | while a song plays |
|---|---|---|
| tap the footswitch | start the song | **nothing**, so a stray foot cannot stop the band |
| hold it 1.5 s | back to the song before | fade out, and wait at the same song |
| Space, Enter, Page Down | start the song | nothing |
| arrows | choose a song | nothing |
| hold Esc 1.5 s | leave the show | fade out; hold it again to leave |
| move the mouse on the teleprompter, Exit | leave the show | asks once, then fades out and leaves |
| any other key | says how to stop | says how to stop |
| B | LED wall black, and back | the same |

**Walking on.** Under Setup, choose a holding picture or film (jpg, png, webp, mp4, webm). The LED
wall shows it, a film on loop and without sound, from **Start the show** until the first song. It
does not come back after a restart in the middle of the show.

**The pedal.** The player puts the GX-100 on a memory by SysEx, then asks it which memory it is on.
If that is not the one, it sends once more, then says so on the teleprompter.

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

## Kept up to date

The site keeps `Rambass Live/Show/<setlist>.json` current: the show as in a gig file, with where in
the folder each file is (`hosted/drive/publish.py`; count-ins the site makes go up beside it). Drive
for desktop brings it over, and once a minute, off stage, the player looks (`player/lib/follow.js`).
For a newer one it takes the unchanged files from the show it has and only the changed ones from the
folder, checks each against its checksum, and switches when all are there. Until then the old show
stays in use and the page names what it is waiting for. The show before is kept.

"Keep the show as it is" stops this, for after the last rehearsal. Choosing an earlier show by hand
ticks it. Gig mode closes Drive, so let the page say "Up to date" before it.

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

"Run the prerequisites check", on the screen Gig check. It takes about a minute, changes nothing, and is
for the gig: while trying things out it is not needed, nothing runs by itself and the show starts
without it. Run it after "Get it ready for the gig", with everything plugged in as it will be on stage.

| what | how |
|---|---|
| **files** | every file of the show on this computer, read whole and compared with its checksum |
| **Google Drive** | see below |
| sound card | connected, stereo, not the one Windows plays its own sounds on |
| **gaps in the sound** | twelve silent seconds on the real card, while the player decodes a whole song over and over and floods its own memory, so the garbage collector runs too. The engine counts every dropout. Any gap is a fault |
| **pedal** | asks the GX-100 who it is |
| **patch changes** | sends up to four sounds of the show, asks the pedal after each which memory it is on, and goes back to the first. If the pedal does not say, it tells you what the pedal has to show now |
| footswitch | connected, and pressed once since the player was opened |
| screens, show file | both screens there, every file as the site sent it |
| airplane mode, or as good | Wi-Fi and Bluetooth off, no network cable |
| sleep, screen saver, notifications, updates, indexing, scans | see gig mode |
| memory | 2 GB free, and not swapping to the disk when there is less, the page file left to Windows |
| disk | quiet, healthy, an SSD, not full |
| processor | not held back by heat or power saving |
| drivers | time taken on the busiest core: that is what makes sound crackle |
| USB | ports do not go to sleep; a Focusrite is not on a hub |
| Windows | restarted in the last two days, no restart waiting, fast start off, no device in trouble, what starts by itself |
| **every program that runs** | assistants (Claude, ChatGPT, Copilot), chats, sync, browsers, remote control, other virus scanners, updaters, game shops, VPNs, "clean-up" and lights programs; anything unknown; and anything at all, Windows included, over 3 % of the processor or 5 MB a second |

"Quit it" and "Quit all" ask a program with a window to close, and end what only hides next to the
clock (Teams does). A program that still asks something, such as to save, is left alone and named.
"This one is fine" is remembered until that program works hard.

During the show the engine goes on counting: a gap is written in the diary with the song and second.

### A new version of the player

It never updates by itself. At home, with internet: "Look for a new version", on the screen
Player, then "Install". It downloads from `live.rambass.com`, checks the file against the checksum the
site gives, asks Windows, and opens again. Shows and settings stay. It is refused during a show. The
first time, or on another computer: the page Show of the site, "Get Ramba Player".

Every change of the player on `main` that passes all tests on Windows becomes a version by itself
(`.github/workflows/player.yml`): `0.2.<number of the run>`, a release of the public repository. The
installer is not signed, so a browser warns about it; the checksum guards against a damaged or half
downloaded file, not against somebody who can publish releases. To go back, take an older one from
the releases on GitHub.

### The files and Google Drive

The player plays its own copy of the show, so Drive is not needed at the gig and is closed by gig
mode. The check compares the two **before** that:

* The show file says where Drive keeps every file the show was made from (backing track, count-in,
  video, card, timed words), by the names in Drive, with its checksum.
* The player finds the synced folder "Rambass Live" by itself (My Drive or Il mio Drive); otherwise
  press "Choose the Google Drive folder".
* It reads each file whole. So it notices one that is missing, in the wrong folder, half synced,
  still only in the cloud, or **different from the show**: then somebody changed it after the show
  was downloaded, and the show has to be downloaded again.
* When all was right, that is remembered for this show, so after Drive is closed it still counts.

A changed tempo, section or pedal sound is in the show list, so it comes in the same way. If Drive
streams its files, make Rambass Live available offline.

So, in this order: let Drive finish, run the check, "Get it ready for the gig", run it again.

### Where this comes from

Searched on 2026-12-27; the pages could only be read through search results from here, not whole.

* Microsoft's own music developer, Pete Brown, [part 1](https://devblogs.microsoft.com/windows-music-dev/unofficial-windows-10-audio-workstation-build-and-tweak-guide-part-1/),
  [part 2](https://devblogs.microsoft.com/windows-music-dev/unofficial-windows-10-audio-workstation-build-and-tweak-guide-part-2/),
  [part 3](https://devblogs.microsoft.com/windows-music-dev/unofficial-windows-10-and-11-audio-workstation-build-and-tweak-guide-part-3/):
  high performance plan, Wi-Fi and Bluetooth off, sound card not on a hub with mouse and webcam. Do
  **not** touch the page file, "background services" scheduling or hyperthreading, and be wary of
  switching the virus scanner off. So gig mode does none of these.
* [Focusrite](https://support.focusrite.com/hc/en-gb/articles/207355205-Optimising-Windows-for-audio): a power plan of its own, USB selective suspend off.
* [Glitch Free](https://download.cantabilesoftware.com/GlitchFree.pdf), by the maker of a live rig program: Windows does not count sound as activity, so sleep must be switched off; Bluetooth off.
* [Chromium's count of dropouts](https://developer.mozilla.org/en-US/docs/Web/API/AudioPlaybackStats).
* [GX-100 MIDI Implementation](https://static.roland.com/assets/media/pdf/GX-100_MIDI_Implementation.pdf): who it is, and where the memory number lies. The same address was read and written on the pedal by the `gx100` repo. **The player itself has not been tried with a pedal.**

### The Scarlett Solo

Most likely the sound card of the gig. It has one stereo output, which is what the player needs.

* Install Focusrite's own driver for its generation at home, while there is internet.
  [Focusrite's list](https://support.focusrite.com/hc/en-gb/articles/14369604878738-Focusrite-compatibility-on-Windows).
* Plug it straight into the computer: it
  [takes its power from USB](https://support.focusrite.com/hc/en-gb/articles/206849399-The-gain-USB-LEDs-are-constantly-flashing-on-my-interface).
* 48 kHz, and a large buffer if the check finds gaps
  ([Focusrite suggests 1024](https://support.focusrite.com/hc/en-gb/articles/23199757297298-Troubleshooting-glitchy-audio-on-Windows)).
  The delay does not matter here, nobody plays through it.
* Windows likes to make a new sound card its own: choose another for Windows, the check says so.
* The big knob sets the level to the PA. Mark it with tape after the sound check.
* Direct monitor off, nothing in the inputs.

Not tried yet with a real one.

Left to a person: C-states in the BIOS, and only if the check finds gaps or busy drivers. Reports
differ on whether that helps.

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
| network | cable, Wi-Fi and Bluetooth switched off, unless "Leave the network and Bluetooth on" is ticked. Bluetooth stays when the keyboard or mouse needs it |
| full speed | Game Mode and fast start off, USB hubs kept awake |
| other programs | OneDrive, Drive, Teams, Claude, ChatGPT and the like are ended; Reaper and browsers are only named |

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
first click. So a changed tempo, count-in or text needs a new show (the next list, or a new download), and
nothing else. A file says with `at` where it starts.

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
