"""Small helpers to move files safely: never overwrite, never leave half-finished copies."""

from __future__ import annotations

import errno
import os
import shutil
from pathlib import Path


def path_key(path: Path) -> str:
    """A comparable form of a path (Windows paths are case-insensitive)."""
    return os.path.normcase(os.path.abspath(path))


def free_path(path: Path, taken: set[str] | None = None) -> Path:
    """`path` if it is free, otherwise 'name (1).ext', 'name (2).ext', ...

    `taken` holds the places already promised to other files; the result is added to it.
    """
    taken = set() if taken is None else taken
    stem, ext = path.stem, path.suffix
    if stem.lower().endswith(".tar"):  # keep "backup.tar.gz" readable: "backup (1).tar.gz"
        stem, ext = stem[:-4], stem[-4:] + ext
    candidate, n = path, 1
    while candidate.exists() or path_key(candidate) in taken:
        candidate = path.with_name(f"{stem} ({n}){ext}")
        n += 1
    taken.add(path_key(candidate))
    return candidate


def move_file(src: Path, dest: Path) -> None:
    """Move a file. If it is locked, fail without leaving a copy at `dest`.

    (shutil.move alone would copy the locked file, then fail to delete the original.)
    """
    try:
        os.rename(src, dest)
    except OSError as exc:
        if exc.errno != errno.EXDEV:  # EXDEV: `dest` is on another drive, so it must be copied
            raise
        shutil.move(str(src), str(dest))


def missing_folders(folder: Path) -> list[Path]:
    """`folder` and its parents that do not exist yet, outermost first."""
    missing = []
    while not folder.exists():
        missing.append(folder)
        folder = folder.parent
    return missing[::-1]


def make_folders(folder: Path) -> list[Path]:
    """Create `folder` (and parents); return the ones that did not exist before."""
    created = missing_folders(folder)
    folder.mkdir(parents=True, exist_ok=True)
    return created
