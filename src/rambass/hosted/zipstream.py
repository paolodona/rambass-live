"""A zip that is written while it is being sent: nothing in memory but one block.

Media does not get smaller, so nothing is compressed, and the exact length is known before the
first byte: the browser can say how long it takes. Each file's checksum goes in front of it, where
every unpacker looks (the shortcut of writing it afterwards confuses some of them), so a file is
read twice, the first time right before its turn. Zip64 where the numbers need it.
"""

from __future__ import annotations

import struct
import time
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from typing import BinaryIO

BLOCK = 256 * 1024
#: From here on a number does not fit its old place and zip64 is used.
LIMIT = 0xFFFFFFFF
UTF8 = 0x800


@dataclass
class Entry:
    """`name` with forward slashes. `file` is open for reading, at any position."""

    name: str
    file: BinaryIO
    size: int
    mtime: float = 0

    @classmethod
    def of(cls, name: str, data: bytes) -> Entry:
        return cls(name, BytesIO(data), len(data), time.time())


class ZipStream:
    """Iterate over it once. It closes the files, also when nobody reads to the end."""

    def __init__(self, entries: list[Entry]) -> None:
        self.entries = entries
        offset = 0
        directory = 0
        for entry in entries:
            name = len(entry.name.encode())
            directory += 46 + name + (12 if offset >= LIMIT else 0)
            offset += 30 + name + entry.size
            if entry.size >= LIMIT:
                raise ValueError(f"{entry.name} is over 4 GB")
        self.big = offset >= LIMIT or offset + directory >= LIMIT
        self.length = offset + directory + (76 if self.big else 0) + 22

    def close(self) -> None:
        for entry in self.entries:
            entry.file.close()

    def __iter__(self) -> Iterator[bytes]:
        try:
            yield from self._parts()
        finally:
            self.close()

    def _parts(self) -> Iterator[bytes]:
        offset, directory = 0, []
        for entry in self.entries:
            name = entry.name.encode()
            crc = 0
            for block in _blocks(entry):
                crc = zlib.crc32(block, crc)
            common = struct.pack("<HHHHIIIH", UTF8, 0, *_stamp(entry.mtime), crc, entry.size,
                                 entry.size, len(name))
            yield b"PK\x03\x04" + struct.pack("<H", 20) + common + struct.pack("<H", 0) + name
            yield from _blocks(entry)
            entry.file.close()
            far = offset >= LIMIT
            extra = struct.pack("<HHQ", 1, 8, offset) if far else b""
            # Made on Unix (3), so the permissions count: a plain file everybody can read.
            directory.append(
                b"PK\x01\x02" + struct.pack("<HH", 3 << 8 | 45, 45 if far else 20) + common
                + struct.pack("<HHHHII", len(extra), 0, 0, 0, 0o100644 << 16,
                              LIMIT if far else offset) + name + extra)
            offset += 30 + len(name) + entry.size
        listed = b"".join(directory)
        yield listed
        count, end = len(directory), offset + len(listed)
        if self.big:
            yield b"PK\x06\x06" + struct.pack("<QHHIIQQQQ", 44, 45, 45, 0, 0, count, count,
                                              len(listed), offset)
            yield b"PK\x06\x07" + struct.pack("<IQI", 0, end, 1)
        yield b"PK\x05\x06" + struct.pack("<HHHHIIH", 0, 0, count, count, len(listed),
                                          LIMIT if self.big else offset, 0)


def _blocks(entry: Entry) -> Iterator[bytes]:
    entry.file.seek(0)
    left = entry.size
    while left:
        block = entry.file.read(min(BLOCK, left))
        if not block:
            raise OSError(f"{entry.name} ended early")
        left -= len(block)
        yield block


def _stamp(mtime: float) -> tuple[int, int]:
    at = time.localtime(max(mtime, 315619200))  # zip dates begin in 1980
    return (at.tm_hour << 11 | at.tm_min << 5 | at.tm_sec // 2,
            (at.tm_year - 1980) << 9 | at.tm_mon << 5 | at.tm_mday)
