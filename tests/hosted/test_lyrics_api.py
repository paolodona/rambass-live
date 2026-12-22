"""The lyrics editor's routes: the words, the timed lines, files from elsewhere."""

from __future__ import annotations

import wave

import pytest
from hosted_helpers import MANLIO, SUPERMAN, TONNO, login

from rambass import lyrics
from rambass.hosted.routers.lyrics import MAX_CUES
from rambass.pieces import pieces_for, untimed_words
from rambass.video import DEFAULT_STYLE

API = f"/api/v1/songs/{MANLIO}"
CUES = [{"start": 8.0, "end": 9.479, "text": "Io ho lavorato"},
        {"start": 9.48, "end": 11.0, "text": "a ROMA!\n(la terza??)"}]
SRT = ("1\r\n00:00:08,000 --> 00:00:09,479\r\nIo ho lavorato\r\n\r\n"
       "2\r\n00:00:09,480 --> 00:00:11,000\r\na ROMA!\r\n(la terza??)\r\n")


@pytest.fixture
def folder(songs):
    return songs / MANLIO


def put(client, cues=CUES, base=None, **more):
    return client.put(f"{API}/lyrics", json={"base_version": base, "cues": cues, **more})


def wav(path, seconds):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(1)
        out.setframerate(1000)
        out.writeframes(b"\x80" * int(seconds * 1000))


# ── reading ──────────────────────────────────────────────────────────────
def test_a_song_nobody_started(client):
    body = client.get(f"{API}/lyrics").json()
    assert body["version"] is None and body["cues"] == [] and body["waiting"] == []
    assert body["sources"] == [] and body["problems"] == []
    assert body["words"] == {"version": None, "text": ""}
    assert body["count_in"] == 8.0  # two bars at 60
    assert body["recording"] == {"pairs": [[0.0, 8.0]], "how": "guess"}


def test_the_screen_is_described_by_what_draws_the_video(client):
    screen = client.get(f"{API}/lyrics").json()["screen"]
    assert screen["font_size"] == DEFAULT_STYLE["font_size"]
    assert screen["margin"] == DEFAULT_STYLE["margin"]
    assert screen["card_font_size"] == 150
    assert screen["title"] == "Manlio"


def test_the_draft_says_it_is_on_the_recordings_clock(client, folder):
    lyrics.save(folder / "lyrics.draft.srt", [lyrics.LyricLine(1, 2, "ciao")])
    (source,) = client.get(f"{API}/lyrics").json()["sources"]
    assert source["path"] == "lyrics.draft.srt" and source["clock"] == "recording"
    assert source["cues"] == [{"start": 1.0, "end": 2.0, "text": "ciao"}]


def test_lyrics_in_bars_are_shown_and_can_be_turned_into_times(client, folder):
    (folder / "lyrics.md").write_text("# M\n[bar 1]\nuno\n[bar 2.3]\ndue\n", encoding="utf-8")
    (source,) = client.get(f"{API}/lyrics").json()["sources"]
    assert source["clock"] == "show"
    # Bar 2 beat 3 at 60 BPM is 6 s into the song, after an 8 s count-in.
    assert source["cues"][0] == {"start": 8.0, "end": 14.0, "text": "uno", "bar": 1, "beat": 1.0}
    assert source["cues"][1]["bar"] == 2 and source["cues"][1]["beat"] == 3.0


def test_the_template_is_not_lyrics(client, folder):
    (folder / "lyrics.md").write_text("# M\n\n[bar 1]\n", encoding="utf-8")
    assert client.get(f"{API}/lyrics").json()["sources"] == []


def test_a_broken_file_is_said_and_does_not_break_the_page(client, folder):
    (folder / "lyrics.srt").write_text("not a time\nwords\n", encoding="utf-8")
    body = client.get(f"{API}/lyrics").json()
    assert body["cues"] == [] and "lyrics.srt" in body["broken"] and body["version"]


def test_where_the_recording_sits_comes_from_the_measured_map(client, folder):
    (folder / "practice").mkdir()
    (folder / "practice" / "align.yaml").write_text(
        "anchors:\n  - {bar: 1, at: 0.7}\n  - {bar: 11, at: 41.7}\n", encoding="utf-8")
    recording = client.get(f"{API}/lyrics").json()["recording"]
    assert recording["how"] == "measured"
    assert recording["pairs"] == [[0.7, 8.0], [41.7, 48.0]]


def test_a_broken_map_is_only_a_guess(client, folder):
    (folder / "practice").mkdir()
    (folder / "practice" / "align.yaml").write_text("anchors: [", encoding="utf-8")
    assert client.get(f"{API}/lyrics").json()["recording"]["how"] == "guess"


# ── saving ───────────────────────────────────────────────────────────────
def test_saving_writes_the_house_format_byte_for_byte(client, folder):
    answer = put(client)
    assert answer.status_code == 200
    data = (folder / "lyrics.srt").read_bytes()
    assert data.replace(b"\r\n", b"\n") == SRT.replace("\r\n", "\n").encode()
    lines = [lyrics.LyricLine(c["start"], c["end"], c["text"]) for c in CUES]
    assert data == lyrics.format_srt(lines).encode()  # exactly what the commands write
    assert data.startswith(b"1\r\n00:00:08,000 --> 00:00:09,479\r\n")
    body = client.get(f"{API}/lyrics").json()
    assert body["version"] == answer.json()["version"] and body["cues"] == CUES


def test_a_stale_save_changes_nothing_and_names_who_was_first(client, member, folder):
    first = put(client).json()["version"]
    assert put(member, CUES[:1], first).status_code == 200
    stale = put(client, CUES, first)
    assert stale.status_code == 409 and stale.json()["author"] == "B"
    assert len(lyrics.load(folder / "lyrics.srt")) == 1
    assert put(client, CUES).status_code == 409  # "must not be there yet"


def test_what_would_break_the_file_or_the_video_is_cleaned(client, folder):
    cues = [{"start": 1, "end": 2, "text": " uno \n\n  due {\\an8}\r\n"},
            {"start": 0.5, "end": 1, "text": "prima"}]
    assert put(client, cues).status_code == 200
    saved = lyrics.load(folder / "lyrics.srt")
    assert [c.text for c in saved] == ["prima", "uno\ndue (/an8)"]


@pytest.mark.parametrize("cue", [
    {"start": 2, "end": 1, "text": "x"}, {"start": -1, "end": 1, "text": "x"},
    {"start": 1, "end": 2, "text": "  \n "}, {"start": 1, "end": 1e9, "text": "x"},
    {"start": 1, "end": 2, "text": "x" * 2000},
])
def test_a_line_that_makes_no_sense_is_refused(client, folder, cue):
    answer = put(client, [cue])
    assert answer.status_code == 422 and answer.json()["message"]
    assert not (folder / "lyrics.srt").exists()


def test_not_a_number_is_refused(client):
    answer = client.put(f"{API}/lyrics", headers={"content-type": "application/json"},
                        content='{"base_version":null,"cues":[{"start":NaN,"end":2,"text":"x"}]}')
    assert answer.status_code == 422


def test_nothing_and_far_too_much_are_refused(client):
    assert put(client, []).status_code == 422
    many = [{"start": i, "end": i + 1, "text": "a"} for i in range(MAX_CUES + 1)]
    assert put(client, many).status_code == 422


def test_what_it_was_timed_on_is_remembered(client, folder):
    timed_on = {"path": "stems/vocals.wav", "bar1": 3.21}
    first = put(client, timed_on=timed_on).json()["version"]
    body = client.get(f"{API}/lyrics").json()
    assert body["timed_on"] == {"path": "stems/vocals.wav", "bar1": 3.21, "count_in": 8.0}
    assert body["recording"] == {"pairs": [[3.21, 8.0]], "how": "saved"}
    # It belongs to these words: other words, saved without it, do not inherit it.
    put(client, CUES[:1], first)
    assert client.get(f"{API}/lyrics").json()["timed_on"] is None


def test_the_count_in_it_was_timed_with_stays_known_until_that_is_settled(client):
    put(client, timed_on={"path": "stems/vocals.wav", "bar1": 3.21, "count_in": 4.0})
    assert client.get(f"{API}/lyrics").json()["timed_on"]["count_in"] == 4.0


def test_a_strange_name_for_what_it_was_timed_on_is_refused(client):
    assert put(client, timed_on={"path": "../x.wav"}).status_code == 422


def test_signed_out_and_elsewhere_are_refused(anonymous, client):
    assert anonymous.get(f"{API}/lyrics").status_code == 401
    assert client.put(f"{API}/lyrics", json={"base_version": None, "cues": CUES},
                      headers={"origin": "https://evil.example.com"}).status_code == 403


# ── checks ───────────────────────────────────────────────────────────────
def test_checks_are_the_commands_own_and_point_at_a_line(client):
    cues = [{"start": 1, "end": 1.05, "text": "a"}, {"start": 1.02, "end": 3, "text": "b" * 50}]
    found = client.post(f"{API}/lyrics/check", json={"cues": cues}).json()["problems"]
    texts = lyrics.problems([lyrics.LyricLine(c["start"], c["end"], c["text"]) for c in cues])
    assert len(found) == len(texts) == 3
    assert [p["cue"] for p in found] == [0, 1, 0]
    assert found[0]["text"] == "On screen for only 50 ms."
    assert "overlap" in found[2]["text"].lower()
    assert all("cue" not in p["text"] for p in found)


def test_a_line_after_the_end_of_the_backing_track(client, songs):
    ref = songs / SUPERMAN
    wav(ref / "render" / "superman.wav", 10)
    late = [{"start": 30, "end": 40, "text": "tardi"}]
    found = client.post(f"/api/v1/songs/{SUPERMAN}/lyrics/check", json={"cues": late}).json()
    assert found["problems"][0]["cue"] == 0 and "13.4" in found["problems"][0]["text"]


def test_checking_nothing_is_fine(client):
    assert client.post(f"{API}/lyrics/check", json={"cues": []}).json() == {"problems": []}


# ── a file from elsewhere ────────────────────────────────────────────────
def read(client, name, text):
    return client.post(f"{API}/lyrics/import", json={"name": name, "text": text})


def test_import_reads_and_writes_nothing(client, folder):
    body = read(client, "02 ForMayGrana.srt", "\ufeff" + SRT).json()
    assert body["cues"] == CUES
    assert not (folder / "lyrics.srt").exists()


def test_import_lrc(client):
    body = read(client, "x.LRC", "[ti:X]\n[00:01.00]uno\n[00:02.50]due\n[00:04.00]\n").json()
    assert body["cues"] == [{"start": 1.0, "end": 2.5, "text": "uno"},
                            {"start": 2.5, "end": 4.0, "text": "due"}]


def test_import_vtt_as_editors_write_it(client):
    text = ("WEBVTT - made by hand\n\nNOTE a remark\n\nSTYLE\n::cue { color: red }\n\n"
            "intro\n00:01.000 --> 00:02.000 align:start\n<v Paolo>ciao</v> <i>a tutti</i>\n\n"
            "01:00:00.000 --> 01:00:01.500\nfine\n")
    body = read(client, "x.vtt", text).json()
    assert body["cues"] == [{"start": 1.0, "end": 2.0, "text": "ciao a tutti"},
                            {"start": 3600.0, "end": 3601.5, "text": "fine"}]


@pytest.mark.parametrize("name, text", [
    ("x.srt", "just words"), ("x.srt", ""), ("x.pdf", "%PDF"), ("x.lrc", "words"),
    ("x.srt", "1\n00:00:05,000 --> 00:00:01,000\nback in time\n"),
])
def test_what_cannot_be_read_is_a_sentence(client, name, text):
    answer = read(client, name, text)
    assert answer.status_code == 422 and answer.json()["message"].endswith(".")


# ── the words before they are timed ──────────────────────────────────────
def test_words_round_trip_with_versions(client, folder):
    assert client.get(f"{API}/words").json() == {"version": None, "text": ""}
    text = "perché già\r\nè più\r\n\r\nfine  "
    first = client.put(f"{API}/words", json={"base_version": None, "text": text})
    assert first.status_code == 200
    assert (folder / "lyrics.txt").read_bytes() == "perché già\nè più\n\nfine\n".encode()
    assert client.get(f"{API}/words").json() == first.json()
    assert client.put(f"{API}/words", json={"base_version": None, "text": "x"}).status_code == 409


def test_half_timed_words_wait_for_the_rest(client, folder, songs):
    put(client)
    client.put(f"{API}/words", json={
        "base_version": None,
        "text": "Io ho\nlavorato\na ROMA! (la terza??)\n\neppure\nin Riviera"})
    assert client.get(f"{API}/lyrics").json()["waiting"] == ["eppure", "in Riviera"]
    piece = next(p for p in pieces_for(client.app.state.store.song(*MANLIO.split("/")))
                 if p.key == "lyrics")
    assert piece.state == "in_progress"
    assert piece.summary == "2 lines timed, 2 still to time."


def test_words_alone_are_a_start(client, folder):
    client.put(f"{API}/words", json={"base_version": None, "text": "uno\ndue"})
    wav(folder / "stems" / "vocals.wav", 1)
    page = client.get(API).json()
    piece = next(p for p in page["pieces"] if p["key"] == "lyrics")
    assert piece["state"] == "in_progress" and "not timed" in piece["summary"]
    assert "lyrics.txt" in [o["path"] for o in piece["outputs"]]


def test_a_song_without_lyrics_still_answers(client):
    assert client.get(f"/api/v1/songs/{TONNO}/lyrics").status_code == 200


def test_pictures_behind_the_words(client, folder):
    (folder / "video").mkdir(exist_ok=True)
    (folder / "video" / "foto.jpg").write_bytes(b"\xff\xd8\xff")
    (folder / "lyrics.md").write_text(
        "[bar 1] image: video/foto.jpg\n[bar 3] image: video/gone.jpg\n", encoding="utf-8")
    (image,) = client.get(f"{API}/lyrics").json()["images"]
    assert (image["path"], image["start"], image["end"]) == ("video/foto.jpg", 8.0, 16.0)
    assert image["sha256"]


def test_the_untimed_tail_is_words_not_layout():
    cues = [lyrics.LyricLine(0, 1, "Ad ogni"), lyrics.LyricLine(1, 2, "donna")]
    assert untimed_words(cues, "Ad ogni donna che vedo\ntoccherei") == ["che vedo", "toccherei"]
    assert untimed_words(cues, "Ad ogni donna") == []
    assert untimed_words(cues, "Altre parole\nqui") == []  # edited since: no guess
    assert untimed_words([], "uno\n\ndue") == ["uno", "due"]


def test_member_may_edit_too(client):
    other = login(client, "b@example.com")
    assert put(other).status_code == 200
