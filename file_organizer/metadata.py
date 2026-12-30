"""When was a photo taken? Reads the EXIF date from JPEG and TIFF-based photos.

EXIF is a small table stored at the start of photo files. We read it ourselves with
`struct` so no extra library is needed. Other files fall back to their file dates.
"""

from __future__ import annotations

import os
import struct
from datetime import datetime
from pathlib import Path

EXIF_POINTER = 0x8769        # tag that points to the EXIF table
DATE_TAGS = (0x9003, 0x0132)  # DateTimeOriginal (when taken), DateTime (last edit)


def file_date(st: os.stat_result) -> datetime:
    """The earlier of the file's 'modified' and 'created' dates."""
    created = getattr(st, "st_birthtime", None) or st.st_mtime
    return datetime.fromtimestamp(max(0, min(st.st_mtime, created)))  # Windows fails before 1970


def date_taken(path: Path) -> datetime | None:
    """The EXIF 'date taken' of a JPEG/TIFF photo, or None."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(256 * 1024)
    except OSError:
        return None
    try:
        if data.startswith(b"\xff\xd8"):           # JPEG: find the EXIF block first
            return _read_tiff_date(_jpeg_exif_block(data))
        if data[:4] in (b"II*\x00", b"MM\x00*"):   # TIFF and many RAW formats
            return _read_tiff_date(data)
    except (struct.error, ValueError, IndexError):
        return None
    return None


def _jpeg_exif_block(data: bytes) -> bytes:
    """JPEG files are a list of segments: FF xx, length, content. EXIF is in segment FF E1."""
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:
        marker = data[pos + 1]
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        if marker == 0xE1 and data[pos + 4:pos + 10] == b"Exif\x00\x00":
            return data[pos + 10:pos + 2 + length]
        if marker == 0xDA:  # image data starts; no EXIF after this
            break
        pos += 2 + length
    return b""


def _read_tiff_date(tiff: bytes) -> datetime | None:
    """EXIF uses the TIFF layout: a header, then tables of 12-byte entries (tag, type, count, value)."""
    if tiff[:2] == b"II":
        order = "<"   # little-endian
    elif tiff[:2] == b"MM":
        order = ">"   # big-endian
    else:
        return None

    def entries(offset: int):
        count = struct.unpack(order + "H", tiff[offset:offset + 2])[0]
        for i in range(count):
            start = offset + 2 + i * 12
            tag, kind, length = struct.unpack(order + "HHI", tiff[start:start + 8])
            yield tag, kind, length, tiff[start + 8:start + 12]

    def text(length: int, raw: bytes) -> str:
        offset = struct.unpack(order + "I", raw)[0]
        return tiff[offset:offset + length].split(b"\x00")[0].decode("ascii", "ignore")

    found: dict[int, str] = {}
    first_table = struct.unpack(order + "I", tiff[4:8])[0]
    for tag, kind, length, raw in entries(first_table):
        if tag == EXIF_POINTER:
            for sub_tag, sub_kind, sub_length, sub_raw in entries(struct.unpack(order + "I", raw)[0]):
                if sub_tag in DATE_TAGS and sub_kind == 2:
                    found[sub_tag] = text(sub_length, sub_raw)
        elif tag in DATE_TAGS and kind == 2:
            found[tag] = text(length, raw)

    for tag in DATE_TAGS:
        try:
            taken = datetime.strptime(found.get(tag, "")[:19], "%Y:%m:%d %H:%M:%S")
        except ValueError:
            continue
        if 1970 <= taken.year <= datetime.now().year + 1:
            return taken
    return None
