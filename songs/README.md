# songs/

One folder per song, grouped by album:

    songs/<album>/<NN>-<slug>/
      song.yaml      the manifest
      lyrics.*       the words and their timing
      source/        the original mix
      stems/         demucs output: drums.wav, bass.wav, ...
      midi/          drum and pedal MIDI
      render/        click, count-in and the backing track
      video/         subtitles, title card and the rendered MP4

**None of this is in git.** live.rambass.com is the master: `rambass pull` brings it here and
`rambass push` sends changes back. Drive has a copy of the media, and a daily zip of the rest
(docs/development.md).

Create a song with `rambass new "Titolo" --album <album>`; `songs/_template/`
is the fully commented reference for what ends up in `song.yaml`.
