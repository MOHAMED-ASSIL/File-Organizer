"""The organizing engine, in two separate steps:

  plan()    looks at the folder and decides where every file should go.
            It never changes anything, so it is safe to call for a preview.
  execute() performs a plan and records every move in a journal (for undo).
"""

from __future__ import annotations

import contextlib
import os
import re
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .classifier import Classifier, Result
from .config import DUPLICATES, Config
from .duplicates import Hasher, find_duplicates, path_key
from .history import APP_FOLDER, Journal, delete_old_runs, make_folders, missing_folders, move_file
from .metadata import date_taken, file_date

SYSTEM_FILES = {"desktop.ini", "thumbs.db", ".ds_store"}
UNFINISHED_DOWNLOADS = {".crdownload", ".part", ".partial", ".download", ".tmp", ".temp", ".!ut"}
# A folder containing one of these is a software project: moving its files would break it.
PROJECT_FOLDERS = {".git", ".svn", "node_modules", ".vscode", ".idea", "venv", ".venv"}
PROJECT_MARKERS = PROJECT_FOLDERS | {"package.json", "pyproject.toml", "setup.py", "requirements.txt",
                                     "cargo.toml", "go.mod", "pom.xml", "build.gradle",
                                     "cmakelists.txt", "makefile"}
# Browsers save a page as "name.html" plus a folder "name_files" (translated in other languages).
SAVED_PAGE_FOLDERS = ("_files", "_fichiers", "-dateien", "_archivos", "_arquivos", "_file")
# Windows marks OneDrive "online-only" files with these attributes; reading them downloads them.
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000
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
    skipped: list[tuple[Path, str]] = field(default_factory=list)   # (path, reason)

    @property
    def protected(self) -> list[tuple[Path, str]]:
        return [(p, why) for p, why in self.skipped if why.startswith("protected")]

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


def names_in(folder: Path) -> set[str]:
    """Lower-case names of everything directly inside `folder` (empty if it cannot be read)."""
    try:
        return {name.lower() for name in os.listdir(folder)}
    except OSError:
        return set()


def is_project(folder: Path) -> bool:
    return not PROJECT_MARKERS.isdisjoint(names_in(folder))


def is_app(folder: Path) -> bool:
    """A macOS app, or a Windows program with its libraries. Installers alone do not count."""
    extensions = {Path(name).suffix for name in names_in(folder)}
    return folder.suffix.lower() == ".app" or {".exe", ".dll"} <= extensions


def is_saved_page(path: Path) -> bool:
    """Whether `path` is the page or the folder of a saved web page that has both."""
    if path.suffix.lower() in (".html", ".htm"):
        return any(path.with_name(path.stem + ending).is_dir() for ending in SAVED_PAGE_FOLDERS)
    for ending in SAVED_PAGE_FOLDERS:
        if path.name.lower().endswith(ending):
            page = path.name[:-len(ending)]
            return any(path.with_name(page + ext).is_file() for ext in (".html", ".htm"))
    return False


def keep_whole_reason(folder: Path) -> str | None:
    """Why the files of `folder` must stay together, or None if they can be sorted."""
    if is_project(folder):
        return "software project"
    if is_app(folder):
        return "app"
    if is_saved_page(folder):
        return "saved web page"
    return None


def is_cloud_only(st: os.stat_result) -> bool:
    return bool(getattr(st, "st_file_attributes", 0) & CLOUD_ONLY)


def is_hidden(path: Path, st: os.stat_result) -> bool:
    return path.name.startswith(".") or bool(getattr(st, "st_file_attributes", 0) & 0x6)  # hidden|system


def unsafe_folder_reason(folder: Path) -> str | None:
    """Why organizing `folder` would be risky, or None if it is fine."""
    folder = folder.resolve()
    if folder.parent == folder:
        return "it is the root of a drive"
    if folder == Path.home().resolve():
        return "it is your home folder (choose a sub-folder such as Downloads)"
    if not PROJECT_FOLDERS.isdisjoint(names_in(folder)):  # a lone "package.json" may be a download
        return "it is a software project"
    if Path(tempfile.gettempdir()).resolve() in folder.parents:
        return None
    if sys.platform == "win32":
        system = [os.environ.get(v) for v in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)",
                                              "ProgramData", "APPDATA", "LOCALAPPDATA")]
    else:
        system = ["/bin", "/etc", "/usr", "/var", "/opt", "/System", "/Library", "/Applications"]
    for s in filter(None, system):
        s = Path(s).resolve()
        if folder == s or s in folder.parents:
            return f"it is a system folder ({s})"
    return None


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
        if is_hidden(path, st):
            return "hidden file"
        if self.config.is_ignored(name):
            return "in your ignore list"
        if is_saved_page(path):
            return "protected: saved web page"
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
                if sub.startswith(".") or (folder == root and sub.lower() in managed):
                    continue
                reason = keep_whole_reason(path)
                if reason:
                    plan.skipped.append((path, f"protected: {reason}"))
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
            cloud_only = is_cloud_only(st)
            result = self.classifier.classify(path, read_content=not cloud_only)
            if result.kind == "protected":
                plan.skipped.append((path, f"protected: {result.reason}"))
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
            dest = self._free_destination(dest, taken)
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
        managed = self.config.managed_folders()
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

    @staticmethod
    def _free_destination(dest: Path, taken: set[str]) -> Path:
        """Never overwrite: use 'name (1).ext' if the destination exists or is already planned."""
        candidate, n = dest, 1
        while candidate.exists() or path_key(candidate) in taken:
            candidate = dest.with_name(f"{dest.stem} ({n}){dest.suffix}")
            n += 1
        taken.add(path_key(candidate))
        return candidate

    # ---- step 3: move the files ---------------------------------------------------------------
    def execute(self, plan: Plan) -> RunResult:
        """Move the files of `plan`, recording each move so the run can be undone."""
        result = RunResult()
        if not plan.actions:
            return result

        # Save the planned moves first: if the run is interrupted, this journal is what undo uses.
        journal = Journal.new(plan.root)
        journal.finished = False
        taken: set[str] = set()
        destinations = [self._free_destination(a.dest, taken) for a in plan.actions]
        folders = [f for parent in {d.parent for d in destinations} for f in missing_folders(parent)]
        journal.record_folders(list(dict.fromkeys(folders)))
        for action, dest in zip(plan.actions, destinations, strict=True):
            journal.record_move(action.src, dest)
        journal.save()

        created: list[Path] = []
        for i, (action, dest) in enumerate(zip(plan.actions, destinations, strict=True)):
            try:
                if dest.exists():  # a file appeared there meanwhile
                    dest = self._free_destination(dest, taken)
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

        # The run is complete: keep only what really happened.
        journal.moves, journal.created_folders, journal.finished = [], [], True
        for action in result.moved:
            journal.record_move(action.src, action.dest)
        journal.record_folders(created)
        if result.moved:
            journal.save()
            delete_old_runs(plan.root)
            result.run_id = journal.run_id
        else:
            journal.delete()

        if plan.options.recursive:  # remove sub-folders that are now empty
            for folder in sorted({a.src.parent for a in result.moved}, key=lambda p: -len(p.parts)):
                while folder != plan.root and plan.root in folder.parents:
                    try:
                        folder.rmdir()  # only works if empty
                    except OSError:
                        break
                    folder = folder.parent
        return result
