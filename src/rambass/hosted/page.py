"""What the screens show: `SongRow`, `SongPage` and the whole set (docs/hosted.md, "API").

The rules about what a piece needs are `rambass.pieces`; this adds the people (approvals,
claims, comments), the running order and the names the browser uses.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import asdict, dataclass, field

from fastapi import FastAPI
from sqlalchemy import text
from sqlmodel import Session, col, select

from ..manifest import MANIFEST_NAME, Song
from ..pieces import (
    RESTS_ON,
    TITLES,
    Piece,
    inside,
    pieces_for,
    progress,
    studio_recording,
    title_only,
)
from ..project import ProjectError
from ..reaper import existing_card, project_length_seconds
from ..setlist import Setlist
from ..songfiles import AUDIO, path_problem, suffix
from .db.models import Approval, Claim, Comment, User
from .errors import ApiError
from .store import Store

log = logging.getLogger("live.page")

SETLIST = "gig.yaml"
RECORDINGS = [".wav", ".mp3", ".m4a", ".flac"]
SKILLS = {"facts": "facts", "drums": "drums", "backing": "mix", "count_in": "mix",
          "lyrics": "words", "video": "video", "pedal": "pedal", "rehearsed": "band"}
#: What to offer first: a yes or no is quicker than a new piece of work.
EASIEST = {"needs_listen": 0, "in_progress": 1, "missing": 2}


@dataclass
class People:
    """Everything people said about songs, read once per request."""

    names: dict[str, str] = field(default_factory=dict)
    approvals: dict[str, dict[str, Approval]] = field(default_factory=lambda: defaultdict(dict))
    claims: dict[str, dict[str, Claim]] = field(default_factory=lambda: defaultdict(dict))

    @classmethod
    def read(cls, db: Session, ref: str | None = None) -> People:
        out = cls(names={u.id: u.name for u in db.exec(select(User))})
        for model, into in ((Approval, out.approvals), (Claim, out.claims)):
            query = select(model)
            for row in db.exec(query.where(model.ref == ref) if ref else query):
                into[row.ref][row.piece] = row
        return out

    def prints(self, ref: str) -> dict[str, str]:
        return {key: row.fingerprint for key, row in self.approvals[ref].items()}

    def name(self, row: Approval | Claim | None) -> str | None:
        return self.names.get(row.user_id) if row else None


def ref_of(song: Song) -> str:
    return f"{song.dir.parent.name}/{song.dir.name}"


def _pieces(song: Song, people: People) -> list[Piece]:
    return [] if song.excluded else pieces_for(song, people.prints(ref_of(song)))


def _row(song: Song, pieces: list[Piece], people: People, position: int | None,
         problem: str | None = None) -> dict:
    ref = ref_of(song)
    approved, total = progress(pieces)
    return {
        "ref": ref, "title": song.title, "album": song.album, "origin": song.drums_origin,
        "position": position,
        "minutes": round(project_length_seconds(song) / 60, 1) if song.length_known else None,
        "approved": approved, "total": total,
        "pieces": [{"key": p.key, "state": p.state, "check_again": p.check_again,
                    "claimed_by": people.name(people.claims[ref].get(p.key))} for p in pieces],
        "problem": problem,
    }


def running_order(store: Store) -> tuple[str, list[str]]:
    """The show's title and song refs from `setlists/gig.yaml`; empty when it is not there."""
    path = store.project.setlists_dir / SETLIST
    try:
        setlist = Setlist.load(path)
    except (ProjectError, ValueError, AttributeError):
        log.warning("no usable %s", SETLIST)
        return "The set", []
    return setlist.name, list(dict.fromkeys(setlist.songs))


def _in_order(store: Store) -> tuple[str, list[Song], list[Song]]:
    """Title, the songs that are played (setlist first, then the rest), and the ones cut."""
    title, refs = running_order(store)
    songs = {ref_of(song): song for song in store.songs()}
    ordered = [songs[ref] for ref in refs if ref in songs]
    ordered += [song for ref, song in songs.items() if ref not in refs]
    return title, [s for s in ordered if not s.excluded], [s for s in ordered if s.excluded]


def _positions(store: Store, songs: list[Song]) -> dict[str, int | None]:
    listed = set(running_order(store)[1])
    count, out = 0, {}
    for song in songs:
        ref = ref_of(song)
        count += ref in listed
        out[ref] = count if ref in listed else None
    return out


def set_page(store: Store, db: Session) -> dict:
    people = People.read(db)
    title, played, cut = _in_order(store)
    positions = _positions(store, played)
    order, todo = [], []
    for song in played:
        position = positions[ref_of(song)]
        try:
            pieces = _pieces(song, people)
            row, jobs = _row(song, pieces, people, position), _todo(song, pieces)
        except Exception:  # noqa: BLE001 -- one odd song must not hide the other twenty-seven
            log.exception("%s cannot be shown", ref_of(song))
            row, jobs = _unreadable_row(song, position), []
        order.append(row)
        todo += jobs
    todo.sort(key=lambda item: EASIEST.get(item.pop("state"), 9))  # stable: set order within
    return {
        "title": title,
        "order": order,
        "excluded": [_row(song, [], people, None) for song in cut],
        "totals": {"approved": sum(r["approved"] for r in order),
                   "total": sum(r["total"] for r in order)},
        "todo": todo,
    }


def _unreadable_row(song: Song, position: int | None) -> dict:
    """The row of a song whose files or facts make no sense: only what cannot go wrong."""
    return {"ref": ref_of(song), "title": song.title, "album": song.album,
            "origin": song.drums_origin, "position": position, "minutes": None,
            "approved": 0, "total": 0, "pieces": [],
            "problem": "The site cannot read this song. Tell Paolo."}


def _todo(song: Song, pieces: list[Piece]) -> list[dict]:
    done = {p.key for p in pieces if p.state == "approved"}
    there = {p.key for p in pieces}
    out = []
    for piece in pieces:
        if piece.key in done or piece.blocked_by:
            continue
        # Nobody can rehearse what is not finished, so it is not offered until it can be done.
        if piece.key == "rehearsed" and (set(RESTS_ON["rehearsed"]) & there) - done:
            continue
        out.append({"ref": ref_of(song), "piece": piece.key, "title": song.title,
                    "piece_title": TITLES[piece.key], "next_action": piece.next_action,
                    "skill": "listen" if piece.state == "needs_listen" else SKILLS[piece.key],
                    "state": piece.state})
    return out


def comment_shape(row: Comment, names: dict[str, str], me: User) -> dict:
    return {"id": row.id, "piece": row.piece, "text": row.text, "author": names.get(row.user_id),
            "mine": row.user_id == me.id, "created_at": row.created_at}


def song_page(app: FastAPI, db: Session, song: Song, me: User) -> dict:
    store: Store = app.state.store
    ref = ref_of(song)
    people = People.read(db, ref)
    pieces = _pieces(song, people)
    _title, played, _cut = _in_order(store)
    positions = _positions(store, played)
    order = [ref_of(s) for s in played]
    at = order.index(ref) if ref in order else None
    comments: dict[str, list[dict]] = defaultdict(list)
    for row in db.exec(select(Comment).where(Comment.ref == ref)
                       .order_by(col(Comment.created_at), text("rowid"))):
        comments[row.piece].append(comment_shape(row, people.names, me))
    full = []
    for piece in pieces:
        yes = people.approvals[ref].get(piece.key)
        # Only what the site can serve: a name its path rules refuse would be a dead link.
        outputs = [{**o, **pitch_of(song, o["path"]), "sha256": store.version(ref, o["path"])}
                   for o in piece.outputs if path_problem(ref, o["path"]) is None]
        full.append({
            **asdict(piece), "outputs": outputs,
            **({"studio": studio_recording(song)} if piece.key == "drums" else {}),
            "approved_by": people.name(yes), "approved_at": yes.created_at if yes else None,
            "claimed_by": people.name(people.claims[ref].get(piece.key)),
            "comments": comments[piece.key],
            "upload": upload_place(store, song, piece),
            "drive": _drive_state(app, db, ref, [o["path"] for o in outputs]),
            "drive_links": _drive_links(app, db, ref, piece.key, [o["path"] for o in outputs]),
        })
    return {
        **_row(song, pieces, people, positions.get(ref)),
        "version": store.version(ref, MANIFEST_NAME),
        "facts": facts(song),
        "sections": [{**s.to_dict(), "beat": s.beat}
                     for s in sorted(song.sections, key=lambda s: s.position)],
        "prev": order[at - 1] if at else None,
        "next": order[at + 1] if at is not None and at + 1 < len(order) else None,
        "pieces": full,
        "excluded": song.excluded,
        "no_words": song.no_words, "title_only": title_only(song),
        "recording": recording_place(store, song),
    }


def recording_place(store: Store, song: Song) -> dict | None:
    """Where the original recording goes, whatever the pieces need right now. The one that is
    there keeps its name, or the song would have two."""
    if song.excluded or song.drums_origin == "a-cappella":
        return None
    there = inside(song, song.source_path())
    return _place(store, song, "the original recording", there.relative_to(song.dir).as_posix()
                  if there else f"source/{song.source_audio or song.slug}", RECORDINGS)


def upload_place(store: Store, song: Song, piece: Piece) -> dict | None:
    """Where a finished file for this piece goes, for the card's Upload button: the very name
    `rambass.pieces` looks for. None where a file is not what the piece needs.

    A path without an ending takes the ending of the file somebody chooses."""
    unsung = title_only(song)
    base, card = inside(song, song.backing_track_path()), existing_card(song)
    places = {
        "backing": ("the backing track", base.relative_to(song.dir).as_posix() if base else
                    f"render/{song.backing_track or f'{song.slug}.wav'}", None),
        "count_in": ("the count-in", "render/sticks.wav", None),
        "video": ("the title card", f"video/{card.name if card else f'{song.slug}-card.png'}",
                  None) if unsung else ("the video", f"video/{song.slug}.mp4", None),
        "pedal": ("the pedal changes", "midi/gx100.mid", None),
    }
    # A part taken from a recording is corrected in song.yaml, where the next run keeps it; a
    # MIDI file drawn by hand would be lost then.
    if song.drums_origin != "extracted":
        places["drums"] = ("the drum part", "midi/drums-restored.mid", None)
    if piece.blocked_by:
        places["lyrics"] = ("a recording of the song", f"source/{song.source_audio or song.slug}",
                            RECORDINGS)
    if piece.key not in places:
        return None
    return _place(store, song, *places[piece.key])


def _place(store: Store, song: Song, what: str, path: str, accept: list[str] | None
           ) -> dict | None:
    accept = accept if accept and suffix(path) not in AUDIO else [suffix(path)]
    ref = ref_of(song)
    if path_problem(ref, path) is not None:
        return None
    return {"what": what, "path": path, "accept": accept,
            "base_version": store.version(ref, path)}


def _drive_state(app: FastAPI, db: Session, ref: str, paths: list[str]) -> dict | None:
    drive = getattr(app.state, "drive_module", None)
    if drive is None or not paths:
        return None
    try:
        return drive.piece_state(db, ref, paths)
    except Exception:  # noqa: BLE001 -- the song page works without Drive
        log.exception("no Drive state for %s", ref)
        return None


def _drive_links(app: FastAPI, db: Session, ref: str, piece: str, paths: list[str]) -> list:
    drive = getattr(app.state, "drive_module", None)
    if drive is None:
        return []
    try:
        return drive.piece_links(db, ref, piece, paths)
    except Exception:  # noqa: BLE001 -- the song page works without Drive
        log.exception("no Drive links for %s", ref)
        return []


def pitch_of(song: Song, path: str) -> dict:
    """What it takes to hear this file at the pitch of the gig: ``{"shift": semitones}``,
    ``{"pitch_unknown": True}`` when nobody has said what the recording is tuned to, or nothing.

    Only the recording and what was taken from it: the backing track is made at the pitch of
    the gig, and drums have none."""
    head = path.partition("/")[0]
    recorded = (head in ("source", "practice") or path == "qa/in-context.wav"
                or (head == "stems" and not path.startswith(("stems/drums.", "stems/parts/"))))
    if not recorded or suffix(path) not in AUDIO:
        return {}
    if song.recording_tuning is None:
        return {"pitch_unknown": True} if song.tuning else {}
    shift = max(-12, min(12, song.tuning - song.recording_tuning))
    return {"shift": shift} if shift else {}


def facts(song: Song) -> dict:
    beats, unit = song.time_signature
    return {"bpm": song.bpm, "key": song.key, "tuning": song.tuning,
            "recording_tuning": song.recording_tuning,
            "bars": song.bars,
            "count_in_bars": song.count_in_bars, "time_signature": f"{beats}/{unit}",
            "notes": song.notes}


def one_piece(song: Song, db: Session, key: str) -> Piece:
    """The piece `key` of a song as it is now, or a 404."""
    for piece in _pieces(song, People.read(db, ref_of(song))):
        if piece.key == key:
            return piece
    raise ApiError(404, "not_found", "This song does not need that piece.")
