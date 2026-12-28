"""Remembers every run so it can be undone.

Each run writes a small JSON "journal" in <folder>/.file_organizer/history/ listing every
move (from -> to) and every folder it created. Undo replays the moves backwards.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

APP_FOLDER = ".file_organizer"
KEEP_RUNS = 100  # older journals are deleted automatically


def history_folder(root: Path) -> Path:
    return root / APP_FOLDER / "history"


def free_path(path: Path) -> Path:
    """`path` if it is free, otherwise 'name (1).ext', 'name (2).ext', ..."""
    candidate, n = path, 1
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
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


def make_folders(folder: Path) -> list[Path]:
    """Create `folder` (and parents); return the ones that did not exist before."""
    created = []
    current = folder
    while not current.exists():
        created.append(current)
        current = current.parent
    folder.mkdir(parents=True, exist_ok=True)
    return list(reversed(created))


def hide_folder(folder: Path) -> None:
    """Hide the history folder in Windows Explorer (names starting with '.' are already hidden elsewhere)."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetFileAttributesW(str(folder), 0x2)  # FILE_ATTRIBUTE_HIDDEN


@dataclass
class Journal:
    root: Path
    file: Path
    date: str
    moves: list[dict] = field(default_factory=list)          # [{"from": ..., "to": ...}]
    created_folders: list[str] = field(default_factory=list)
    undone: bool = False

    @property
    def run_id(self) -> str:
        return self.file.stem

    @classmethod
    def new(cls, root: Path) -> Journal:
        now = datetime.now()
        return cls(root, history_folder(root) / f"{now:%Y%m%d-%H%M%S-%f}.json",
                   now.isoformat(sep=" ", timespec="seconds"))

    @classmethod
    def load(cls, file: Path, root: Path) -> Journal:
        data = json.loads(file.read_text(encoding="utf-8"))
        return cls(root, file, data["date"], data["moves"], data["created_folders"], data["undone"])

    def relative(self, path: Path) -> str:
        return Path(os.path.relpath(path, self.root)).as_posix()

    def record_move(self, src: Path, dest: Path) -> None:
        self.moves.append({"from": self.relative(src), "to": self.relative(dest)})

    def record_folders(self, folders: list[Path]) -> None:
        self.created_folders += [self.relative(f) for f in folders]

    def save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        hide_folder(self.root / APP_FOLDER)
        data = {"date": self.date, "undone": self.undone, "moves": self.moves,
                "created_folders": self.created_folders}
        self.file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def list_runs(root: Path) -> list[Journal]:
    """All runs in `root`, newest first."""
    runs = []
    for file in sorted(history_folder(root).glob("*.json"), reverse=True):
        with contextlib.suppress(OSError, ValueError, KeyError):
            runs.append(Journal.load(file, root))
    return runs


def delete_old_runs(root: Path, keep: int = KEEP_RUNS) -> None:
    for file in sorted(history_folder(root).glob("*.json"), reverse=True)[keep:]:
        with contextlib.suppress(OSError):
            file.unlink()


@dataclass
class UndoResult:
    run: Journal | None
    restored: int = 0
    errors: list[str] = field(default_factory=list)


def undo(root: Path, run_id: str | None = None) -> UndoResult:
    """Undo the latest run that is not undone yet, or the run named `run_id`."""
    root = Path(root).resolve()
    runs = list_runs(root)
    if run_id:
        run = next((r for r in runs if r.run_id == run_id), None)
        if run is None or run.undone:
            raise ValueError(f"No run '{run_id}' to undo (see the 'history' command)")
    else:
        run = next((r for r in runs if not r.undone and r.moves), None)
    result = UndoResult(run)
    if run is None:
        return result

    failed = []  # moves to try again next time, e.g. the file is open in another program
    for move in reversed(run.moves):
        moved_to, original = root / move["to"], root / move["from"]
        if not moved_to.exists():
            result.errors.append(f"cannot find {move['to']} (moved or deleted since?)")
            continue
        try:
            target = free_path(original)
            make_folders(target.parent)
            move_file(moved_to, target)
            result.restored += 1
        except OSError as exc:
            result.errors.append(f"{move['to']}: {exc.strerror or exc} (undo again to retry)")
            failed.append(move)

    # Remove the folders this run created, deepest first, if they are empty again.
    for folder in sorted(run.created_folders, key=lambda f: f.count("/"), reverse=True):
        with contextlib.suppress(OSError):
            (root / folder).rmdir()

    if failed:
        run.moves = failed[::-1]  # back to the original order
    else:
        run.undone = True
    run.save()
    return result
