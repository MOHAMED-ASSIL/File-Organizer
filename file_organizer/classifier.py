"""Decides where one file belongs.

Four steps, in order:
  1. Protected?  Keys, certificates, credentials        -> never moved
  2. Suspicious? A program pretending to be something else -> "Suspicious" folder
  3. Type:       from the extension, or from the file's first bytes when the
                 extension is missing or unknown (e.g. "attachment" that is really a PDF)
                 (shortcuts have no type folder: they stay where they are)
  4. Name rules: refine the type (e.g. "Screenshot ..." -> Images/Screenshots)

The security check is a simple safety net, not an antivirus.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .config import OTHER, SUSPICIOUS, Config

# The first bytes ("magic numbers") of common formats.
SIGNATURES: list[tuple[bytes, str]] = [
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF8", ".gif"),
    (b"%PDF-", ".pdf"),
    (b"PK\x03\x04", ".zip"),
    (b"PK\x05\x06", ".zip"),
    (b"Rar!\x1a\x07", ".rar"),
    (b"7z\xbc\xaf\x27\x1c", ".7z"),
    (b"\x1f\x8b", ".gz"),
    (b"ID3", ".mp3"),
    (b"fLaC", ".flac"),
    (b"OggS", ".ogg"),
    (b"\x1aE\xdf\xa3", ".mkv"),
    (b"II*\x00", ".tif"),
    (b"MM\x00*", ".tif"),
    (b"SQLite format 3\x00", ".sqlite"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", ".doc"),  # old Office format
    (b"{\\rtf", ".rtf"),
    (b"\x7fELF", ".elf"),                          # Linux program
    (b"\xfe\xed\xfa\xce", ".macho"),               # macOS programs (4 variants)
    (b"\xfe\xed\xfa\xcf", ".macho"),
    (b"\xce\xfa\xed\xfe", ".macho"),
    (b"\xcf\xfa\xed\xfe", ".macho"),
]
PROGRAM_TYPES = {".exe", ".elf", ".macho"}

# Extensions where program content is normal.
PROGRAM_EXTENSIONS = {"exe", "msi", "com", "scr", "dll", "sys", "cpl", "ocx", "efi", "drv",
                      "elf", "so", "o", "bin", "run", "out", "appimage", "macho", "dylib", "pyd"}
# Used in tricks like "invoice.pdf.exe".
DECOY_EXTENSIONS = {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "jpg", "jpeg",
                    "png", "gif", "mp3", "mp4", "avi", "mov", "zip", "rar"}
RUNNABLE_EXTENSIONS = {"exe", "scr", "com", "pif", "bat", "cmd", "vbs", "js", "jar", "msi",
                       "ps1", "lnk", "hta", "cpl"}
# Shortcuts stay where they are: people click them there (e.g. on the Desktop).
SHORTCUT_EXTENSIONS = {"lnk", "url", "webloc", "desktop"}
# Invisible characters that reverse text: "invoice\u202efdp.exe" is displayed "invoiceexe.pdf".
# (U+200E and U+200F are left out: they are common in Arabic names and cannot reverse letters.)
DIRECTION_TRICKS = set("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


@dataclass(frozen=True)
class Result:
    category: str
    reason: str
    kind: str = "move"             # "move" | "suspicious" | "protected"
    new_extension: str | None = None  # for files without extension, e.g. ".pdf"


def read_header(path: Path, size: int = 512) -> bytes:
    try:
        with open(path, "rb") as fh:
            return fh.read(size)
    except OSError:
        return b""


def detect_type(header: bytes) -> str | None:
    """Guess a file type from its first bytes; returns an extension such as '.png'."""
    if not header:
        return None
    for magic, ext in SIGNATURES:
        if header.startswith(magic):
            return ext
    if header.startswith(b"MZ") and b"\x00" in header[:64]:   # Windows program
        return ".exe"
    if header[4:8] == b"ftyp":                                 # MP4 family
        brand = header[8:12]
        if brand == b"qt  ":
            return ".mov"
        if brand in (b"heic", b"mif1"):
            return ".heic"
        return ".mp4"
    if header.startswith(b"RIFF"):
        return {b"WEBP": ".webp", b"WAVE": ".wav", b"AVI ": ".avi"}.get(header[8:12])
    if b"\x00" not in header:                                  # plain text
        start = header.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        if start.startswith((b"<!doctype html", b"<html")):
            return ".html"
        if start.startswith((b"{", b"[")):
            return ".json"
        return ".txt"
    return None


def detect_zip_type(path: Path) -> str:
    """Word, Excel, PowerPoint, EPUB, APK and JAR files are ZIP archives inside."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            mimetype = zf.read("mimetype").decode("ascii", "ignore") if "mimetype" in names else ""
    except Exception:  # damaged or password-protected: zipfile raises many kinds of errors
        return ".zip"
    for prefix, ext in (("word/", ".docx"), ("xl/", ".xlsx"), ("ppt/", ".pptx")):
        if any(n.startswith(prefix) for n in names):
            return ext
    for key, ext in (("epub", ".epub"), ("opendocument.text", ".odt"),
                     ("opendocument.spreadsheet", ".ods"), ("opendocument.presentation", ".odp")):
        if key in mimetype:
            return ext
    if "AndroidManifest.xml" in names:
        return ".apk"
    if "META-INF/MANIFEST.MF" in names:
        return ".jar"
    return ".zip"


def is_key_file(header: bytes) -> bool:
    """Private keys and certificates, whatever their file name."""
    start = header.lstrip(b"\xef\xbb\xbf \t\r\n")
    if start.startswith((b"PuTTY-User-Key-File", b"ssh-rsa ", b"ssh-ed25519 ")):
        return True
    first_line = start[:80]
    return start.startswith(b"-----BEGIN ") and (b"KEY" in first_line or b"CERTIFICATE" in first_line)


def security_warning(name: str, ext: str, content_type: str | None) -> str | None:
    """Return why a file looks dangerous, or None."""
    if any(ch in DIRECTION_TRICKS for ch in name):
        return "hidden character that reverses the name (hides the real extension)"
    parts = name.lower().split(".")
    if len(parts) >= 3 and parts[-1] in RUNNABLE_EXTENSIONS and parts[-2].strip() in DECOY_EXTENSIONS:
        return f"double extension .{parts[-2].strip()}.{parts[-1]} (common malware trick)"
    if re.search(r"\s{3,}\.\w{1,5}$", name):
        return "real extension pushed out of view with spaces"
    is_version = ext.isdigit()  # "libfoo.so.1" and "tool-1.2.3" are normal names on Linux
    if content_type in PROGRAM_TYPES and ext and not is_version and ext not in PROGRAM_EXTENSIONS:
        return f"a program disguised as .{ext}"
    return None


class Classifier:
    def __init__(self, config: Config):
        self.config = config
        self.folder_for_extension = config.extension_map()

    def classify(self, path: Path, read_content: bool = True) -> Result:
        """`read_content=False` is used for online-only (cloud) files: only the name is used."""
        name, ext = path.name, path.suffix.lower().lstrip(".")
        header = read_header(path) if read_content else b""
        content_type = detect_type(header)

        # 1. Protected
        if self.config.is_protected(name) or is_key_file(header):
            return Result("", "key or credentials file", "protected")
        if ext == "key" and not header.startswith(b"PK"):  # Keynote files are ZIPs; others are keys
            return Result("", ".key file that is not a presentation (probably a key)", "protected")

        # 2. Suspicious
        warning = security_warning(name, ext, content_type)
        if warning:
            return Result(SUSPICIOUS, warning, "suspicious")

        # 3. Type
        new_extension = None
        category = self.folder_for_extension.get(ext)
        if category:
            reason = f"extension .{ext}"
        elif ext in SHORTCUT_EXTENSIONS:
            return Result("", "shortcut", "protected")
        else:
            if content_type == ".zip":
                content_type = detect_zip_type(path)
            category = self.folder_for_extension.get((content_type or "").lstrip("."))
            if category:
                reason = f"content is {content_type.lstrip('.').upper()}"
                if not ext:
                    new_extension = content_type
            else:
                category, reason = OTHER, "unknown type"

        # 4. Name rules
        for rule in self.config.rules:
            if rule.matches(path.stem, category):
                return Result(rule.category, f"rule '{rule.name}'", new_extension=new_extension)
        return Result(category, reason, new_extension=new_extension)
