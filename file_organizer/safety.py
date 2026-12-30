"""What must be left alone: system folders, projects, apps, saved web pages, hidden files...

(Keys and disguised programs are recognised in classifier.py, because that needs the content.)
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

SYSTEM_FILES = {"desktop.ini", "thumbs.db", ".ds_store"}
UNFINISHED_DOWNLOADS = {".crdownload", ".part", ".partial", ".download", ".tmp", ".temp", ".!ut"}
# Signs of a software project: moving its files would break it.
PROJECT_FOLDERS = {".git", ".svn", "node_modules", ".vscode", ".idea", "venv", ".venv"}
PROJECT_MARKERS = PROJECT_FOLDERS | {"package.json", "pyproject.toml", "setup.py", "requirements.txt",
                                     "cargo.toml", "go.mod", "pom.xml", "build.gradle",
                                     "cmakelists.txt", "makefile"}
# Browsers save a page as "name.html" plus a folder "name_files" (translated in other languages).
SAVED_PAGE_FOLDERS = ("_files", "_fichiers", "-dateien", "_archivos", "_arquivos", "_file")
# Windows marks OneDrive "online-only" files with these attributes; reading them downloads them.
CLOUD_ONLY = 0x1000 | 0x40000 | 0x400000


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


def is_hidden(path: Path) -> bool:
    try:
        attributes = getattr(path.stat(), "st_file_attributes", 0)  # only exists on Windows
    except OSError:
        attributes = 0
    return path.name.startswith(".") or bool(attributes & 0x6)  # hidden or system


def unsafe_folder_reason(folder: Path) -> str | None:
    """Why organizing `folder` would be risky, or None if it is fine."""
    folder = folder.resolve()
    if folder.parent == folder:
        return "it is the root of a drive"
    home = Path.home().resolve()
    if folder == home:
        return "it is your home folder (choose a sub-folder such as Downloads)"
    if folder in home.parents:
        return "it contains your home folder"
    if not PROJECT_FOLDERS.isdisjoint(names_in(folder)):  # a lone "package.json" may be a download
        return "it is a software project"
    if is_app(folder):
        return "it contains an app (a program with its .dll files)"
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
