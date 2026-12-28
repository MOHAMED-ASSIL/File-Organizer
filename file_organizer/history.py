"""Remembers every run so it can be undone.

Each run writes a small JSON "journal" in <folder>/.file_organizer/history/ listing every
move (from -> to) and every folder it created. Undo replays the moves backwards.

The journal is written before the first file moves, then updated when the run ends. If the
program is killed or the power goes out in between, undo still knows what to put back.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .files import free_path, make_folders, move_file

APP_FOLDER = ".file_organizer"
KEEP_RUNS = 1000  # older journals are deleted automatically


def history_folder(root: Path) -> Path:
    return root / APP_FOLDER / "history"


def is_inside(root: Path, path: str) -> bool:
    """Whether `root / path` stays inside `root` ("../x" and "C:/x" do not)."""
    return root in Path(os.path.abspath(root / path)).parents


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
    finished: bool = True  # False while a run is in progress, or if it was interrupted

    @property
    def run_id(self) -> str:
        return self.file.stem

    @classmethod
    def new(cls, root: Path) -> Journal:
        now = datetime.now()
        return cls(root, history_folder(root) / f"{now:%Y%m%d-%H%M%S-%f}.json",
                   now.isoformat(sep=" ", timespec="seconds"), finished=False)

    @classmethod
    def load(cls, file: Path, root: Path) -> Journal:
        """Read a journal. Raises ValueError, KeyError or TypeError if the file is damaged."""
        data = json.loads(file.read_text(encoding="utf-8"))
        return cls(root, file, str(data["date"]),
                   moves=[{"from": str(move["from"]), "to": str(move["to"])} for move in data["moves"]],
                   created_folders=[str(folder) for folder in data["created_folders"]],
                   undone=data["undone"],
                   finished=data.get("finished", True))  # not in journals written by 1.0.0

    def relative(self, path: Path) -> str:
        return Path(os.path.relpath(path, self.root)).as_posix()

    def record_move(self, src: Path, dest: Path) -> None:
        self.moves.append({"from": self.relative(src), "to": self.relative(dest)})

    def record_folders(self, folders: list[Path]) -> None:
        self.created_folders += [self.relative(f) for f in folders]

    def save(self) -> None:
        """Write the journal. A crash while saving leaves the previous version intact."""
        self.file.parent.mkdir(parents=True, exist_ok=True)
        hide_folder(self.root / APP_FOLDER)
        data = {"date": self.date, "undone": self.undone, "finished": self.finished,
                "moves": self.moves, "created_folders": self.created_folders}
        temporary = self.file.with_suffix(".tmp")
        with open(temporary, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2, ensure_ascii=False))
            fh.flush()
            os.fsync(fh.fileno())  # make sure it is really on the disk, not only in memory
        os.replace(temporary, self.file)

    def finish(self, moves: list[tuple[Path, Path]], created_folders: list[Path]) -> None:
        """The run is complete: replace the planned moves by what really happened."""
        self.moves, self.created_folders, self.finished = [], [], True
        for src, dest in moves:
            self.record_move(src, dest)
        self.record_folders(created_folders)
        if self.moves:
            self.save()
            delete_old_runs(self.root)
        else:
            self.delete()

    def delete(self) -> None:
        """Remove the journal of a run that moved nothing."""
        self.file.unlink(missing_ok=True)
        for folder in (self.file.parent, self.root / APP_FOLDER):
            with contextlib.suppress(OSError):
                folder.rmdir()  # only works if empty


def list_runs(root: Path) -> list[Journal]:
    """All runs in `root`, newest first. Damaged journals are left out."""
    runs = []
    for file in sorted(history_folder(root).glob("*.json"), reverse=True):
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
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

    # The history file travels with the folder (e.g. on a USB stick), so do not trust it blindly.
    paths = [path for move in run.moves for path in (move["from"], move["to"])] + run.created_folders
    if not all(is_inside(root, path) for path in paths):
        raise ValueError(f"the history of run '{run.run_id}' points outside this folder, so nothing "
                         "was moved (was it changed by another program?)")

    failed = []  # moves to try again next time, e.g. the file is open in another program
    for move in reversed(run.moves):
        moved_to, original = root / move["to"], root / move["from"]
        if not moved_to.exists():
            if not run.finished and original.exists():
                continue  # the run was interrupted before this file was moved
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
