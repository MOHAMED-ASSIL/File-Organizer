"""Finds files with exactly the same content.

Comparing every file byte by byte would be slow, so we narrow down in three steps:
  1. same size                        (free: the size is already known)
  2. same hash of the first 64 KB     (cheap)
  3. same SHA-256 hash of the whole file (exact)
Only files that survive all three are duplicates.
"""

from __future__ import annotations

import hashlib
import os
from collections import defaultdict
from pathlib import Path

PARTIAL_BYTES = 64 * 1024


def path_key(path: Path) -> str:
    """A comparable form of a path (Windows paths are case-insensitive)."""
    return os.path.normcase(os.path.abspath(path))


class Hasher:
    """Computes file hashes, remembering them so no file is read twice."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, bool], str] = {}

    def hash(self, path: Path, whole_file: bool) -> str:
        key = (path_key(path), whole_file)
        if key not in self._cache:
            digest = hashlib.sha256()
            with open(path, "rb") as fh:
                if whole_file:
                    while chunk := fh.read(1024 * 1024):
                        digest.update(chunk)
                else:
                    digest.update(fh.read(PARTIAL_BYTES))
            self._cache[key] = digest.hexdigest()
        return self._cache[key]

    def same_content(self, a: Path, b: Path) -> bool:
        try:
            return (a.stat().st_size == b.stat().st_size
                    and self.hash(a, False) == self.hash(b, False)
                    and self.hash(a, True) == self.hash(b, True))
        except OSError:
            return False


def _group_by(paths: list[Path], key) -> list[list[Path]]:
    """Group paths by key(path); keep only groups with 2 or more files."""
    groups: dict = defaultdict(list)
    for p in paths:
        try:
            value = key(p)
        except OSError:
            continue  # unreadable file: skip it
        if value is not None:
            groups[value].append(p)
    return [g for g in groups.values() if len(g) > 1]


def find_duplicates(paths: list[Path], hasher: Hasher | None = None) -> list[list[Path]]:
    """Return groups of identical (non-empty) files."""
    hasher = hasher or Hasher()
    unique = list({path_key(p): p for p in paths}.values())
    result = []
    # "or None" leaves out empty files: they are all identical but never real duplicates
    for same_size in _group_by(unique, lambda p: p.stat().st_size or None):
        for same_start in _group_by(same_size, lambda p: hasher.hash(p, False)):
            result.extend(_group_by(same_start, lambda p: hasher.hash(p, True)))
    return result
