"""Safely try the organizer on one of your real folders.

    python scripts/test_drive.py                 (a window asks which folder)
    python scripts/test_drive.py "C:\\my\\folder"

Your folder is never changed. The script works on a copy made next to it:
copy -> preview report -> organize the copy -> check nothing was lost
     -> undo -> check everything is back exactly -> PASS / FAIL.
"""

from __future__ import annotations

__test__ = False  # a tool, not a test file (stops pytest from collecting it)

import hashlib  # noqa: E402
import html  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402
import sys  # noqa: E402
import webbrowser  # noqa: E402
from collections import Counter  # noqa: E402
from collections.abc import Callable  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from file_organizer import Config, Options, Organizer, Plan, undo  # noqa: E402
from file_organizer.cli import human_size, open_with_system  # noqa: E402
from file_organizer.files import free_path  # noqa: E402
from file_organizer.history import APP_FOLDER  # noqa: E402
from file_organizer.safety import unsafe_folder_reason  # noqa: E402

Snapshot = dict[str, str]  # relative path -> SHA-256 of the content


def snapshot(root: Path) -> Snapshot:
    """Fingerprint of every file in `root` (the organizer's history folder excluded)."""
    result = {}
    for folder, subfolders, names in os.walk(root):
        subfolders[:] = [s for s in subfolders if s != APP_FOLDER]
        for name in names:
            path = Path(folder) / name
            result[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


@dataclass
class Check:
    name: str
    problems: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.problems


def check_nothing_lost(before: Snapshot, after: Snapshot) -> Check:
    """Every file must still exist somewhere, with the same content."""
    missing = Counter(before.values()) - Counter(after.values())
    name_of = {content: path for path, content in before.items()}
    return Check("No file was lost or changed", [f"lost or changed: {name_of[c]}" for c in missing])


def check_restored(before: Snapshot, after: Snapshot) -> Check:
    """After undo, every file must be back at its exact place."""
    problems = [f"not back in place: {p}" for p in sorted(before.keys() - after.keys())]
    problems += [f"left in the wrong place: {p}" for p in sorted(after.keys() - before.keys())]
    return Check("Undo put everything back", problems)


@dataclass
class TestDrive:
    source: Path
    copy: Path
    report: Path
    plan: Plan | None = None
    checks: list[Check] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(c.passed for c in self.checks)


def run(source: Path, options: Options, *, ask: Callable[[str], bool], pause: Callable[[str], None],
        show: Callable[[Path], None], say: Callable[[str], None] = print) -> TestDrive:
    source = source.resolve()
    drive = TestDrive(source, free_path(source.with_name(source.name + " (test copy)")),
                      free_path(source.with_name(source.name + " - test report.html")))

    say("1/5  Copying your folder...")
    shutil.copytree(source, drive.copy, copy_function=shutil.copy2)
    before = snapshot(drive.copy)

    say("2/5  Making the preview...")
    organizer = Organizer(Config.load())
    drive.plan = organizer.plan(drive.copy, options)
    write_report(drive)
    show(drive.report)
    if not drive.plan.actions or not ask("     The preview opened in your browser. Organize the copy?"):
        return drive

    say("3/5  Organizing the copy...")
    result = organizer.execute(drive.plan)
    drive.checks.append(Check("Every file could be moved", [f"{a.src.name}: {m}" for a, m in result.errors]))
    drive.checks.append(check_nothing_lost(before, snapshot(drive.copy)))
    show(drive.copy)
    pause("4/5  The organized copy is open. Look around, then press Enter to undo... ")

    say("5/5  Undoing and checking...")
    undo_result = undo(drive.copy)
    drive.checks.append(check_restored(before, snapshot(drive.copy)))
    drive.checks[-1].problems += undo_result.errors
    write_report(drive)
    return drive


def write_report(drive: TestDrive) -> None:
    """A simple HTML page: safety checks, then where every file goes."""
    e = html.escape
    rows = []
    for a in drive.plan.actions:
        colour = {"duplicate": "#a06000", "suspicious": "#c62828"}.get(a.kind, "inherit")
        rows.append(f"<tr style='color:{colour}'><td>{e(a.src.relative_to(drive.plan.root).as_posix())}</td>"
                    f"<td>{e(a.dest.relative_to(drive.plan.root).as_posix())}</td><td>{e(a.reason)}</td></tr>")
    for path, why in [*drive.plan.protected, *drive.plan.skipped]:
        rows.append(f"<tr style='color:#777'><td>{e(path.relative_to(drive.plan.root).as_posix())}</td>"
                    f"<td>(stays)</td><td>{e(why)}</td></tr>")
    checks = "".join(
        f"<p style='background:{'#dafbe1' if c.passed else '#ffebe9'};padding:8px'>"
        f"{'PASS' if c.passed else 'FAIL'} - {e(c.name)}"
        + "".join(f"<br>&nbsp;&nbsp;{e(p)}" for p in c.problems[:30]) + "</p>"
        for c in drive.checks) or "<p>Checks run after you organize the copy.</p>"
    drive.report.write_text(
        "<!DOCTYPE html><meta charset='utf-8'><title>Test drive</title>"
        "<body style='font-family:Segoe UI,sans-serif;max-width:1000px;margin:30px auto'>"
        f"<h1>Test drive: {e(drive.source.name)}</h1>"
        f"<p>{len(drive.plan.actions)} files to move ({human_size(drive.plan.total_size)}). "
        "Your original folder was not touched.</p>"
        f"<h2>Safety checks</h2>{checks}"
        "<h2>Where each file goes</h2><p>Would <i>you</i> put each file there? Note anything wrong.</p>"
        "<table style='border-collapse:collapse;width:100%' border='1' cellpadding='6'>"
        "<tr><th>File</th><th>Goes to</th><th>Why</th></tr>" + "".join(rows) + "</table>",
        encoding="utf-8")


def yes(question: str) -> bool:
    return input(question + " [Y/n] ").strip().lower() in ("", "y", "yes")


def choose_folder() -> Path | None:
    if len(sys.argv) > 1:
        return Path(sys.argv[1])
    import tkinter as tk
    from tkinter import filedialog
    window = tk.Tk()
    window.withdraw()
    chosen = filedialog.askdirectory(title="Choose a folder to test (it will not be changed)")
    window.destroy()
    return Path(chosen) if chosen else None


def main() -> int:
    source = choose_folder()
    if source is None or not source.is_dir():
        print("No folder chosen.")
        return 1
    reason = unsafe_folder_reason(source)
    if reason:
        print(f"Please choose another folder: {reason}.")
        return 1
    print(f"Testing on a copy of: {source.resolve()}")
    has_subfolders = any(p.is_dir() for p in source.iterdir())
    recursive = has_subfolders and yes("It has sub-folders. Sort the files inside them too?")

    drive = run(source, Options(recursive=recursive), ask=yes, pause=input,
                show=lambda p: webbrowser.open(p.as_uri()) if p.suffix == ".html" else open_with_system(p))

    print()
    for check in drive.checks:
        print(f"  {'PASS' if check.passed else 'FAIL'}  {check.name}")
        for problem in check.problems[:10]:
            print(f"        {problem}")
    if drive.checks:
        print("\n  " + ("ALL CHECKS PASSED" if drive.passed else "SOME CHECKS FAILED"))
    print(f"  Report: {drive.report}")
    if drive.copy.exists() and yes(f"\nDelete the test copy '{drive.copy.name}'?"):
        shutil.rmtree(drive.copy)
    return 0 if drive.passed or not drive.checks else 1


if __name__ == "__main__":
    sys.exit(main())
