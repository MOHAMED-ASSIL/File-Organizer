"""Settings: which file types go to which folder, plus files to protect or ignore.

The built-in settings below cover common files. Anyone can add their own folders,
name rules and exclusions in a small JSON settings file (`fo settings` opens it);
those additions are merged on top of the built-in settings.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Special folders the organizer creates.
OTHER = "Other"
DUPLICATES = "Duplicates"
SUSPICIOUS = "Suspicious"

# Folder -> file extensions. A "/" creates a sub-folder.
CATEGORIES: dict[str, list[str]] = {
    "Images": ["jpg", "jpeg", "jfif", "png", "gif", "bmp", "tif", "tiff", "webp", "heic", "heif",
               "avif", "svg", "ico", "raw", "cr2", "nef", "arw", "dng", "psd"],
    "Videos": ["mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v", "mpg", "mpeg", "3gp"],
    "Audio": ["mp3", "wav", "flac", "aac", "ogg", "m4a", "wma", "opus", "aiff", "mid", "midi"],
    "Documents/PDF": ["pdf"],
    "Documents/Word": ["doc", "docx", "odt", "rtf", "pages"],
    "Documents/Spreadsheets": ["xls", "xlsx", "xlsm", "ods", "csv", "numbers"],
    "Documents/Presentations": ["ppt", "pptx", "odp", "key"],
    "Documents/Text": ["txt", "md", "log", "tex"],
    "Documents/Ebooks": ["epub", "mobi", "azw3", "fb2", "djvu"],
    "Archives": ["zip", "rar", "7z", "tar", "gz", "tgz", "bz2", "xz", "iso", "img"],
    "Programs": ["exe", "msi", "apk", "deb", "rpm", "dmg", "pkg", "appimage", "jar"],
    "Code": ["py", "js", "ts", "java", "c", "cpp", "h", "cs", "go", "rs", "php", "rb", "swift",
             "kt", "html", "css", "sh", "bat", "ps1", "sql", "ipynb", "json", "xml", "yaml", "yml", "ini"],
}

# Files that are never moved: private keys, certificates, password vaults, secrets.
PROTECT: list[str] = [
    "*.pem", "*.crt", "*.cer", "*.p12", "*.pfx", "*.ppk", "*.gpg", "*.kdbx",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "known_hosts", "authorized_keys",
    ".env", ".env.*", "credentials*.json", "wallet.dat",
]


@dataclass
class Rule:
    """Sends a file to `category` when its name (without extension) matches `pattern`.

    pattern:    a regular expression, case-insensitive (e.g. "invoice|receipt")
    applies_to: optional - only for these type folders (e.g. ["Images"])
    """

    name: str
    pattern: str
    category: str
    applies_to: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        try:
            re.compile(self.pattern)
        except re.error as exc:
            raise ValueError(f"rule '{self.name}': invalid pattern {self.pattern!r} ({exc})") from None

    def matches(self, stem: str, type_folder: str) -> bool:
        if self.applies_to and type_folder.split("/")[0] not in self.applies_to:
            return False
        return re.search(self.pattern, stem, re.IGNORECASE) is not None


RULES: list[Rule] = [
    Rule("Screenshots", r"screen\s?shot|screen[_\- ]?capture|capture d.?[ée]cran",
         "Images/Screenshots", ["Images"]),
]

# Written by `fo settings` the first time. Keys starting with "_" are ignored.
STARTER_SETTINGS = {
    "_help": [
        "Add your own settings here; they are added to the built-in ones.",
        "categories: folder -> list of extensions (use / for sub-folders).",
        "rules: send files whose NAME matches a pattern (regular expression) to a folder.",
        "ignore: files the organizer never touches.  protect: extra files never moved.",
        "Example: copy the content of _example into the real keys below.",
    ],
    "_example": {
        "categories": {"Design": ["fig", "sketch", "xd"]},
        "rules": [{"name": "Invoices", "pattern": "invoice|receipt", "category": "Documents/Invoices"}],
        "ignore": ["*.bak"],
        "protect": ["*.secret"],
    },
    "categories": {},
    "rules": [],
    "ignore": [],
    "protect": [],
}


def settings_path() -> Path:
    """%APPDATA%\\FileOrganizer\\settings.json on Windows, ~/.config/file-organizer elsewhere."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "FileOrganizer" / "settings.json"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "file-organizer" / "settings.json"


def clean_folder_name(name: str) -> str:
    """'Documents\\Invoices/' -> 'Documents/Invoices'. Rejects '..' and drive letters."""
    parts = [p.strip() for p in str(name).replace("\\", "/").split("/")]
    parts = [p for p in parts if p and p not in (".", "..") and ":" not in p]
    if not parts:
        raise ValueError(f"invalid folder name: {name!r}")
    return "/".join(parts)


def as_list(value: str | list) -> list[str]:
    """Lets people write "*.bak" instead of ["*.bak"] in their settings."""
    return [value] if isinstance(value, str) else [str(v) for v in value]


@dataclass
class Config:
    categories: dict[str, list[str]] = field(
        default_factory=lambda: {k: list(v) for k, v in CATEGORIES.items()})
    rules: list[Rule] = field(default_factory=lambda: list(RULES))
    ignore: list[str] = field(default_factory=list)
    protect: list[str] = field(default_factory=lambda: list(PROTECT))

    def extension_map(self) -> dict[str, str]:
        """{'pdf': 'Documents/PDF', ...}"""
        return {ext: folder for folder, exts in self.categories.items() for ext in exts}

    def is_protected(self, name: str) -> bool:
        return any(fnmatch.fnmatch(name.lower(), p.lower()) for p in self.protect)

    def is_ignored(self, name: str) -> bool:
        return any(fnmatch.fnmatch(name.lower(), p.lower()) for p in self.ignore)

    def managed_folders(self) -> set[str]:
        """Top-level folders the organizer creates (lower-case). They are never re-sorted."""
        names = {c.split("/")[0] for c in self.categories} | {r.category.split("/")[0] for r in self.rules}
        return {n.lower() for n in names | {OTHER, DUPLICATES, SUSPICIOUS}}

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        """Built-in settings plus the user's additions, if the settings file exists."""
        path = path or settings_path()
        config = cls()
        if path.is_file():
            try:
                config.add(json.loads(path.read_text(encoding="utf-8-sig")))  # with or without a BOM
            except KeyError as exc:
                raise ValueError(f"problem in your settings file {path}:\n"
                                 f"       a rule is missing the key {exc}") from None
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValueError(f"problem in your settings file {path}:\n       {exc}") from None
        return config

    def add(self, data: dict) -> None:
        """Merge user settings into these settings."""
        for folder, exts in data.get("categories", {}).items():
            folder = clean_folder_name(folder)
            exts = [e.lower().lstrip(".") for e in as_list(exts)]
            for existing in self.categories.values():  # an extension belongs to one folder only
                existing[:] = [e for e in existing if e not in exts]
            self.categories.setdefault(folder, []).extend(exts)
        new_rules = [Rule(r.get("name", r["category"]), r["pattern"], clean_folder_name(r["category"]),
                          as_list(r.get("applies_to", []))) for r in data.get("rules", [])]
        self.rules = new_rules + self.rules
        self.ignore += as_list(data.get("ignore", []))
        self.protect += as_list(data.get("protect", []))


def create_settings_file() -> Path:
    """Create the user's settings file with an example, if it does not exist yet."""
    path = settings_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(STARTER_SETTINGS, indent=2), encoding="utf-8")
    return path
