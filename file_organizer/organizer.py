"""The organizing engine, in two separate steps:

  plan()    looks at the folder and decides where every file should go.
            It never changes anything, so it is safe to call for a preview.
  execute() performs a plan and records every move in a journal (for undo).
"""

from __future__ import annotations

import contextlib
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .classifier import Classifier, Result
from .config import DUPLICATES, SUSPICIOUS, Config
from .duplicates import Hasher, find_duplicates
from .files import free_path, make_folders, missing_folders, move_file, path_key
from .history import APP_FOLDER, Journal
from .metadata import date_taken, file_date
from .safety import (
    SYSTEM_FILES,
    UNFINISHED_DOWNLOADS,
    is_cloud_only,
    is_hidden,
    is_saved_page,
    keep_whole_reason,
)

COPY_NAME = re.compile(r"\(\d+\)$|[ _-]copy( \d+)?$|- copie$|^copy of", re.IGNORECASE)


@dataclass
class Options:
    recursive: bool = False     # also sort files inside sub-folders
    by_date: bool = False       # add Year/Month folders (photo date taken, else file date)
    duplicates: bool = True     # move exact duplicates to "Duplicates"
    min_age: float = 0          # skip files changed less than this many seconds ago


@dataclass
class Action:
    src: Path
    dest: Path
    category: str
    reason: str
    size: int
    kind: str = "move"  # "move" | "duplicate" | "suspicious"


@dataclass
class Plan:
    root: Path
    options: Options
    actions: list[Action] = field(default_factory=list)
    protected: list[tuple[Path, str]] = field(default_factory=list)  # (path, reason): shown to the user
    skipped: list[tuple[Path, str]] = field(default_factory=list)    # (path, reason): only counted

    @property
    def total_size(self) -> int:
        return sum(a.size for a in self.actions)

    def count(self, kind: str) -> int:
        return sum(1 for a in self.actions if a.kind == kind)

    def by_category(self) -> dict[str, int]:
        return dict(sorted(Counter(a.category for a in self.actions).items()))


@dataclass
class RunResult:
    moved: list[Action] = field(default_factory=list)
    errors: list[tuple[Action, str]] = field(default_factory=list)
    run_id: str | None = None


def _original_first(path: Path):
    """Sort key: the most 'original' copy first (not named '(1)'/'copy', then oldest)."""
    st = path.stat()
    return (bool(COPY_NAME.search(path.stem)), getattr(st, "st_birthtime", st.st_mtime), path.name)


class Organizer:
    def __init__(self, config: Config | None = None):
        self.config = config or Config()
        self.classifier = Classifier(self.config)

    # ---- step 1: find the files ------------------------------------------------------
    def _skip_reason(self, path: Path, st: os.stat_result, options: Options) -> str | None:
        name = path.name.lower()
        if name in SYSTEM_FILES or name.startswith("~$"):
            return "system or lock file"
        if path.suffix.lower() in UNFINISHED_DOWNLOADS:
            return "unfinished download"
        if is_hidden(path):
            return "hidden file"
        if self.config.is_ignored(name):
            return "in your ignore list"
        if options.min_age and time.time() - st.st_mtime < options.min_age:
            return "changed a moment ago (may still be in use)"
        return None

    def _files(self, root: Path, options: Options, plan: Plan) -> list[Path]:
        """Files to consider; in recursive mode, skips organizer folders, hidden folders,
        and folders that must stay whole (projects, apps, saved web pages)."""
        if not options.recursive:
            return [p for p in root.iterdir() if p.is_file() and not p.is_symlink()]
        files = []
        managed = self.config.managed_folders() | {APP_FOLDER}
        for folder, subfolders, names in os.walk(root):
            folder = Path(folder)
            keep = []
            for sub in subfolders:
                path = folder / sub
                if is_hidden(path) or (folder == root and sub.lower() in managed):
                    continue
                reason = keep_whole_reason(path)
                if reason:
                    plan.protected.append((path, reason))
                    continue
                keep.append(sub)
            subfolders[:] = keep
            files += [folder / n for n in names if not (folder / n).is_symlink()]
        return files

    # ---- step 2: decide where each file goes ---------------------------------------------
    def plan(self, root: Path | str, options: Options | None = None) -> Plan:
        """Decide where every file goes. Changes nothing on disk."""
        options = options or Options()
        root = Path(root).resolve()
        if not root.is_dir():
            raise NotADirectoryError(f"Not a folder: {root}")
        plan = Plan(root, options)

        candidates: list[tuple[Path, os.stat_result, Result, bool]] = []
        for path in self._files(root, options, plan):
            try:
                st = path.stat()
            except OSError:
                plan.skipped.append((path, "cannot be read"))
                continue
            reason = self._skip_reason(path, st, options)
            if reason:
                plan.skipped.append((path, reason))
                continue
            if is_saved_page(path):
                plan.protected.append((path, "saved web page"))
                continue
            cloud_only = is_cloud_only(st)
            result = self.classifier.classify(path, read_content=not cloud_only)
            if result.kind == "protected":
                plan.protected.append((path, result.reason))
            else:
                candidates.append((path, st, result, cloud_only))

        hasher = Hasher()
        duplicate_of = self._find_duplicates(root, candidates, hasher) if options.duplicates else {}
        taken: set[str] = set()   # destinations already used by this plan

        for path, st, result, cloud_only in candidates:
            kind, category, reason = result.kind, result.category, result.reason
            if path_key(path) in duplicate_of:
                kind, category = "duplicate", DUPLICATES
                reason = f"identical to {duplicate_of[path_key(path)].relative_to(root).as_posix()}"
            folder = root.joinpath(*category.split("/"))
            if options.by_date and kind == "move":
                when = (None if cloud_only else date_taken(path)) or file_date(st)
                folder = folder / f"{when:%Y}" / f"{when:%m}"
            dest = folder / (path.name + (result.new_extension or ""))
            if result.new_extension:
                reason += f", added {result.new_extension}"

            if path_key(dest) == path_key(path):
                plan.skipped.append((path, "already in place"))
                continue
            if (kind == "move" and options.duplicates and not cloud_only and dest.exists()
                    and not is_cloud_only(dest.stat()) and hasher.same_content(path, dest)):
                kind, category = "duplicate", DUPLICATES
                reason = f"identical to {dest.relative_to(root).as_posix()}"
                dest = root / DUPLICATES / dest.name
            dest = free_path(dest, taken)
            plan.actions.append(Action(path, dest, category, reason, st.st_size, kind))

        plan.actions.sort(key=lambda a: (a.category.lower(), a.src.name.lower()))
        return plan

    def _find_duplicates(self, root: Path, candidates, hasher: Hasher) -> dict[str, Path]:
        """{duplicate file: original}. Files already organized count as originals.
        Suspicious and online-only files are left out (suspicious must stay quarantined)."""
        new_files = {path: st.st_size for path, st, result, cloud_only in candidates
                     if result.kind == "move" and not cloud_only}
        if not new_files:
            return {}
        new = {path_key(p) for p in new_files}
        sizes = set(new_files.values())  # an organized file of any other size cannot be a match
        organized = []
        # A file in Duplicates or Suspicious is not an original: a new copy must still be sorted.
        managed = self.config.managed_folders() - {DUPLICATES.lower(), SUSPICIOUS.lower()}
        for top in root.iterdir():  # real folder names: Linux treats "Images" and "images" as different
            if top.is_dir() and top.name.lower() in managed:
                for folder, _, names in os.walk(top):
                    for path in (Path(folder) / n for n in names):
                        with contextlib.suppress(OSError):  # unreadable file: skip it
                            st = path.stat()
                            if st.st_size in sizes and not is_cloud_only(st):
                                organized.append(path)
        duplicate_of = {}
        for group in find_duplicates([*new_files, *organized], hasher):
            already_organized = [p for p in group if path_key(p) not in new]
            if already_organized:
                original = already_organized[0]
            else:
                original = min(group, key=_original_first)
            for p in group:
                if p != original and path_key(p) in new:
                    duplicate_of[path_key(p)] = original
        return duplicate_of

    # ---- step 3: move the files ---------------------------------------------------------------
    def execute(self, plan: Plan) -> RunResult:
        """Move the files of `plan`, recording each move so the run can be undone."""
        result = RunResult()
        if not plan.actions:
            return result

        # Save the planned moves first: if the run is interrupted, this journal is what undo uses.
        journal = Journal.new(plan.root)
        taken: set[str] = set()
        destinations = [free_path(action.dest, taken) for action in plan.actions]
        for action, dest in zip(plan.actions, destinations, strict=True):
            journal.record_move(action.src, dest)
        folders = [f for parent in {d.parent for d in destinations} for f in missing_folders(parent)]
        journal.record_folders(list(dict.fromkeys(folders)))
        journal.save()

        created: list[Path] = []
        for i, (action, dest) in enumerate(zip(plan.actions, destinations, strict=True)):
            try:
                if dest.exists():  # a file appeared there meanwhile
                    dest = free_path(dest, taken)
                    journal.moves[i]["to"] = journal.relative(dest)
                    journal.save()
                created += make_folders(dest.parent)
                move_file(action.src, dest)
                action.dest = dest
                result.moved.append(action)
            except OSError as exc:
                message = exc.strerror or str(exc)
                if isinstance(exc, PermissionError):
                    message += " (is it open in another program?)"
                result.errors.append((action, message))

        journal.finish([(action.src, action.dest) for action in result.moved], created)
        if result.moved:
            result.run_id = journal.run_id
        if plan.options.recursive:
            self._remove_empty_folders(plan.root, {action.src.parent for action in result.moved})
        return result

    @staticmethod
    def _remove_empty_folders(root: Path, folders: set[Path]) -> None:
        """Remove those of `folders` that are now empty, and their parents, but never `root`."""
        for folder in sorted(folders, key=lambda f: len(f.parts), reverse=True):
            with contextlib.suppress(OSError):  # rmdir fails, on purpose, if a folder is not empty
                while root in folder.parents:
                    folder.rmdir()
                    folder = folder.parent
