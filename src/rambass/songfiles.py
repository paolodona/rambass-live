"""Which files belong to a song, by name: shared by the hosted site and `rambass pull/push`.

Pure and stdlib only. A path here is relative and POSIX, below one song folder. The rules are
the same on both sides because a name the server accepts has to be one a Windows checkout and
Google Drive can hold as well, and a name the server sends must never lead out of the folder.
"""

from __future__ import annotations

import re
from pathlib import Path

#: `ref` of the files that belong to no song: `setlists/*.yaml`.
PROJECT_REF = "_project"

SUBFOLDERS = ("source", "stems", "midi", "render", "video", "practice", "reaper", "qa")
TOP_LEVEL = re.compile(r"song\.yaml|provenance\.yaml|lyrics(\.draft)?\.(srt|vtt|lrc|md)"
                       r"|lyrics\.txt|lyrics\.teleprompter\.srt|lyrics-heard\.yaml")
SETLIST = re.compile(r"setlists/[A-Za-z0-9][A-Za-z0-9._-]*\.yaml")
SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")

_BAD_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"\\|?*]')
_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?", re.IGNORECASE)

AUDIO = frozenset({".wav", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg", ".opus"})
VIDEO = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi"})
IMAGES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})
MEDIA = AUDIO | VIDEO | IMAGES
TEXT = frozenset({".yaml", ".yml", ".srt", ".vtt", ".lrc", ".md", ".ass", ".txt"})

#: What the site takes at most, by kind. The small kinds are read whole to draw a page, on a
#: server with little memory; the biggest real one is a 30 kB song.yaml.
YAML = 256 * 1024
WORDS = 1024 * 1024
SMALL = 5 * 1024 * 1024
MEDIUM = 50 * 1024 * 1024
BIG = 2 * 1024**3


def size_limit(path: str) -> int:
    """The most bytes a file of this name may have."""
    kind = suffix(path)
    if kind in AUDIO | VIDEO:
        return BIG
    if kind in (".yaml", ".yml"):
        return YAML
    if kind in (".srt", ".vtt", ".lrc", ".md"):
        return WORDS
    return SMALL if kind in TEXT | {".mid", ".midi"} else MEDIUM


def size_problem(path: str, size: int) -> str | None:
    """Why a file of this size is refused, as a sentence, or None when it is fine."""
    limit = size_limit(path)
    if size <= limit:
        return None
    most = (f"{limit // 1024**3} GB" if limit >= 1024**3 else
            f"{limit // 1024**2} MB" if limit >= 1024**2 else f"{limit // 1024} KB")
    return f"{path.rpartition('/')[2]} is too big. The site takes files of this kind up to {most}."


def suffix(path: str) -> str:
    return Path(path).suffix.lower()


def valid_ref(ref: str) -> bool:
    if ref == PROJECT_REF:
        return True
    parts = ref.split("/")
    return len(parts) == 2 and all(SLUG.fullmatch(p) for p in parts)


def _fits(name: str) -> bool:
    """Linux counts a name in bytes, 255 at most, and then cannot even look for a longer one."""
    try:
        return len(name.encode("utf-8")) <= 240
    except UnicodeEncodeError:
        return False


def path_problem(ref: str, path: str) -> str | None:
    """Why `path` is not a file of `ref`, as a sentence, or None when it is fine."""
    bad = f"{path!r} is not a file that belongs to a song."
    if not path or len(path) > 240 or _BAD_CHARS.search(path):
        return bad
    if ref == PROJECT_REF:
        return None if SETLIST.fullmatch(path) else bad
    parts = path.split("/")
    for part in parts:
        if (not part or part.startswith(".") or part.endswith((".", " ")) or part != part.strip()
                or _RESERVED.fullmatch(part) or not _fits(part)):
            return bad
    if len(parts) == 1:
        return None if TOP_LEVEL.fullmatch(path) else bad
    return None if parts[0] in SUBFOLDERS and len(parts) <= 6 else bad


def is_scratch(path: str) -> bool:
    """Files in a song folder nobody shares: rebuilt per click, backups, waveform caches."""
    parts = path.split("/")
    low = [p.lower() for p in parts]
    return (
        any(p.startswith(".") for p in parts)
        or low[-1].endswith((".bak", ".rpp-bak", ".reapeaks", ".tmp"))
        or path.startswith(("qa/clips/", "midi/sections/"))
        or (low[0] == "reaper" and ("backups" in low[1:-1] or "peaks" in low[1:-1]))
    )
