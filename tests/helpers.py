"""Shared test tools: a fresh temporary folder per test, and small fake files."""

from __future__ import annotations

import os
import struct
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"x" * 64
EXE = b"MZ" + b"\x90\x00" * 40          # looks like a Windows program
LINUX_PROGRAM = b"\x7fELF" + b"\x00" * 60
MAC_PROGRAM = b"\xcf\xfa\xed\xfe" + b"\x00" * 60
PRIVATE_KEY = b"-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n-----END OPENSSH PRIVATE KEY-----\n"


def jpeg_with_date(taken: str = "2019:05:17 08:30:00") -> bytes:
    """A tiny JPEG whose EXIF says when the photo was taken."""
    tiff = b"II*\x00" + struct.pack("<I", 8)
    tiff += struct.pack("<H", 1) + struct.pack("<HHII", 0x8769, 4, 1, 26) + struct.pack("<I", 0)
    tiff += struct.pack("<H", 1) + struct.pack("<HHII", 0x9003, 2, 20, 44) + struct.pack("<I", 0)
    tiff += taken.encode("ascii") + b"\x00"
    exif = b"Exif\x00\x00" + tiff
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + b"\xff\xd9"


def word_file(path: Path) -> Path:
    """A minimal .docx-style ZIP."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<doc/>")
    return path


class TempFolder(unittest.TestCase):
    """Gives each test an empty folder, and keeps your real settings file out of the tests."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name).resolve()
        self.root = base / "work"
        self.root.mkdir()
        env = {"APPDATA": str(base / "appdata"), "XDG_CONFIG_HOME": str(base / "appdata"), "NO_COLOR": "1"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def make(self, name: str, data: bytes = b"hello", age: float = 0) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if age:
            t = time.time() - age
            os.utime(path, (t, t))
        return path

    def files(self) -> list[str]:
        """Every file in the test folder (the organizer's history excluded)."""
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*")
                      if p.is_file() and ".file_organizer" not in p.parts)
