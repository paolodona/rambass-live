"""Which song file lives where in Drive, and names a Windows desktop can hold.

Pure functions. Drive for desktop mirrors these folders onto Paolo's Windows machine, so
a title such as ``Intro Portamistica Z.Z.I.`` cannot be used as it stands: Windows drops
the last dot, and the mirror then disagrees with Drive about what the folder is called.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import PurePosixPath

from ...songfiles import is_scratch, path_problem

#: Song folder -> folder under the song in Drive.
FOLDERS = {
    "source": "Audio",
    "render": "Audio",
    "stems": "Audio/Stems",
    "midi": "MIDI",
    "video": "Video",
    "practice": "Practice",
    "reaper": "Reaper",
}
LYRICS = "Lyrics"
#: Made for every song, so there is somewhere to drop things before anything goes up.
STANDARD = ("Audio", "MIDI", "Lyrics", "Video", "Practice", "Reaper")

_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", re.IGNORECASE)
_IGNORED_NAMES = {"desktop.ini", "thumbs.db", "icon\r"}
_IGNORED_SUFFIXES = (
    ".tmp", ".temp", ".part", ".partial", ".crdownload", ".lock", ".lnk",
    ".rpp-bak", ".rpp-undo", ".reapeaks", ".reapindex", ".gdoc", ".gsheet", ".gslides",
)
_SMALL = {"in", "e", "di", "da", "del", "la", "il", "un", "and", "the", "of"}
_BASE = re.compile(r"(^|[^a-z])base([^a-z]|$)", re.IGNORECASE)
MAX_NAME = 120


def safe_name(name: str) -> str:
    """*name* as a file or folder name that Windows, macOS and Drive all accept."""
    out = unicodedata.normalize("NFC", name)
    out = "".join(" " if unicodedata.category(c) in ("Cc", "Cf") else c for c in out)
    out = out.replace('"', "'").replace("?", "").replace("*", "")
    out = re.sub(r"[<>:/\\|]", "-", out)
    out = re.sub(r"\s+", " ", out).strip().rstrip(". ")
    if len(out) > MAX_NAME:
        stem, dot, ext = out.rpartition(".")
        if dot and len(ext) <= 8:
            out = stem[: MAX_NAME - len(ext) - 1].rstrip(". ") + "." + ext
        else:
            out = out[:MAX_NAME].rstrip(". ")
    if not out:
        return "_"
    return f"_{out}" if _RESERVED.fullmatch(out) else out


def album_title(slug: str) -> str:
    words = slug.replace("_", "-").split("-")
    return safe_name(" ".join(
        w if i and w in _SMALL else w[:1].upper() + w[1:] for i, w in enumerate(words) if w
    ))


def song_title(track: int, title: str) -> str:
    return safe_name(f"{track:02d} {title}" if track else title)


def ignored(name: str) -> bool:
    """Temporary files, hidden files, and what Reaper and Windows leave behind."""
    low = name.casefold()
    return (
        low.startswith((".", "~"))
        or low in _IGNORED_NAMES
        or low.endswith(_IGNORED_SUFFIXES)
        or low.endswith("~")
    )


def is_reaper_project(name: str) -> bool:
    return name.casefold().endswith(".rpp")


def project_path(ref: str) -> str:
    """The one Reaper project of a song that the app makes and keeps up to date (`rambass.rpp`)."""
    return f"reaper/{re.sub(r'^[0-9]+-', '', ref.rpartition('/')[2])}.RPP"


def drive_place(path: str) -> tuple[str, str] | None:
    """``stems/drums.wav`` -> ``("Audio/Stems", "drums.wav")``; None when it stays here."""
    parts = PurePosixPath(path).parts
    if not parts or is_scratch(path) or any(ignored(p) for p in parts):
        return None
    if len(parts) == 1:
        return (LYRICS, safe_name(path)) if path.casefold().startswith("lyrics.") else None
    if parts[0] not in FOLDERS:
        return None
    folder = "/".join([FOLDERS[parts[0]], *(safe_name(p) for p in parts[1:-1])])
    return folder, safe_name(parts[-1])


def goes_up(path: str, ref: str = "") -> bool:
    """A Reaper project is read from Drive and never written there, but for the app's own one."""
    return drive_place(path) is not None and (
        not is_reaper_project(path) or bool(ref) and path == project_path(ref))


def local_path(folder: str, name: str, *, bases: tuple[str, ...] = ()) -> str | None:
    """Where a new file found in *folder* of a song belongs; None when nothing fits."""
    name = safe_name(name)
    head, _, rest = folder.partition("/")
    low = head.casefold()
    if low == "lyrics":
        if rest or not name.casefold().startswith("lyrics."):
            return None
        found = name.casefold()
        return None if path_problem("a/b", found) else found
    if low == "audio":
        first, _, deeper = rest.partition("/")
        if first.casefold() == "stems":
            root, rest = "stems", deeper
        elif name.casefold() in {b.casefold() for b in bases if b} or _BASE.search(
            name.rpartition(".")[0]
        ):
            root = "render"
        else:
            root = "source"
    else:
        root = {"midi": "midi", "video": "video", "practice": "practice",
                "reaper": "reaper"}.get(low, "")
        if not root:
            return None
    middle = [safe_name(p) for p in rest.split("/") if p]
    found = "/".join([root, *middle, name])
    return None if path_problem("a/b", found) else found


def beside(name: str, tag: str) -> str:
    """``x.wav``, ``site`` -> ``x (site).wav``."""
    stem, dot, ext = name.rpartition(".")
    return safe_name(f"{stem} ({tag}).{ext}" if dot and stem else f"{name} ({tag})")
