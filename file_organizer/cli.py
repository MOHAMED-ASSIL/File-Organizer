"""Command-line interface.

    fo preview  [folder]   (p)  show what would happen - nothing is moved
    fo organize [folder]   (o)  organize the folder (asks first)
    fo undo     [folder]   (u)  undo the last run
    fo history  [folder]   (h)  list past runs
    fo watch    [folder]   (w)  keep organizing new files until Ctrl+C
    fo settings            (s)  open your settings file
    fo gui      [folder]        open the window

The folder defaults to the current folder, so `cd Downloads` then `fo p` works.
(The window starts with Downloads instead.)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from . import __version__
from .config import Config, create_settings_file
from .history import list_runs, undo
from .organizer import Options, Organizer, Plan
from .safety import unsafe_folder_reason

WATCH_WAIT = 10  # seconds a file must stay unchanged before watch mode moves it


# ---- small helpers -------------------------------------------------------------------------
def color(text: str, code: str) -> str:
    """Colour text in terminals that support it (bold=1, red=31, green=32, yellow=33, grey=90)."""
    if not (sys.stdout and sys.stdout.isatty()) or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{code}m{text}\033[0m"


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def open_with_system(path: Path) -> None:
    """Open a file or folder with the default program."""
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def ask(question: str) -> str:
    try:
        return input(question).strip().lower()
    except EOFError:  # no keyboard (e.g. input is piped): treat as "no"
        return ""


def rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


# ---- output ----------------------------------------------------------------------------------
def show_plan(plan: Plan, details: bool) -> None:
    print(color(f"\n{plan.root}", "1"))
    if plan.protected:
        print(color(f"\n  Protected, left in place ({len(plan.protected)}):", "36"))
        for path, why in plan.protected:
            print(color(f"    {rel(path, plan.root)}  ({why})", "36"))
    if not plan.actions:
        print(color("\n  Nothing to organize: this folder is already tidy.", "32"))
        return

    print()
    for category, count in plan.by_category().items():
        print(f"  {category:<32}{count:>5}")
    print(color(f"  {'Total':<32}{len(plan.actions):>5}   ({human_size(plan.total_size)})", "1"))

    suspicious = [a for a in plan.actions if a.kind == "suspicious"]
    if suspicious:
        print(color(f"\n  Warning: {len(suspicious)} suspicious file(s) will be put in 'Suspicious':", "31"))
        for a in suspicious:
            print(color(f"    ! {a.src.name}: {a.reason}", "31"))
    if plan.count("duplicate"):
        print(color(f"\n  {plan.count('duplicate')} duplicate(s) will go to 'Duplicates' "
                    "(nothing is deleted).", "33"))

    if details:
        print(color("\n  Where each file goes:", "1"))
        for a in plan.actions:
            note = "" if a.reason.startswith("extension") else color(f"  ({a.reason})", "90")
            print(f"    {rel(a.src, plan.root)}  ->  {rel(a.dest, plan.root)}{note}")
    if plan.skipped:
        print(color(f"\n  {len(plan.skipped)} file(s) skipped (hidden, in use, unfinished downloads...).",
                    "90"))


# ---- commands --------------------------------------------------------------------------------
def get_folder(args: argparse.Namespace) -> Path:
    folder = Path(args.folder).expanduser().resolve()
    if not folder.is_dir():
        raise SystemExit(f"error: not a folder: {folder}")
    return folder


def get_safe_folder(args: argparse.Namespace) -> Path:
    """The folder to organize; stops if that would be risky, unless --force is used."""
    folder = get_folder(args)
    reason = unsafe_folder_reason(folder)
    if reason and not args.force:
        raise SystemExit(f"error: refusing to organize {folder}\n       because {reason}. "
                         "Add --force if you are sure.")
    return folder


def get_options(args: argparse.Namespace) -> Options:
    return Options(recursive=args.recursive, by_date=args.by_date, duplicates=not args.no_duplicates)


def cmd_preview(args: argparse.Namespace) -> int:
    folder = get_safe_folder(args)
    plan = Organizer(Config.load()).plan(folder, get_options(args))
    show_plan(plan, details=True)
    if plan.actions:
        print(color("\n  Preview only - nothing was moved. To do it, run 'fo organize' with the same "
                    "folder and options.", "33"))
    return 0


def cmd_organize(args: argparse.Namespace) -> int:
    folder = get_safe_folder(args)
    organizer = Organizer(Config.load())
    plan = organizer.plan(folder, get_options(args))
    show_plan(plan, details=False)
    if not plan.actions:
        return 0
    if not args.yes:
        if ask(f"\nMove {len(plan.actions)} file(s)? [y/N] ") not in ("y", "yes"):
            print("Cancelled.")
            return 0
    result = organizer.execute(plan)
    print(color(f"\nDone: {len(result.moved)} file(s) moved.", "32"))
    for action, message in result.errors:
        print(color(f"  Not moved: {action.src.name} - {message}", "31"))
    if result.moved:
        print(color("To undo:  fo undo" + ("" if args.folder == "." else f' "{folder}"'), "90"))
    return 1 if result.errors else 0


def cmd_undo(args: argparse.Namespace) -> int:
    folder = get_folder(args)
    result = undo(folder, args.run)
    if result.run is None:
        print("Nothing to undo.")
        return 0
    print(color(f"Undid the run of {result.run.date}: {result.restored} file(s) put back.", "32"))
    for error in result.errors:
        print(color(f"  {error}", "31"))
    return 1 if result.errors else 0


def cmd_history(args: argparse.Namespace) -> int:
    folder = get_folder(args)
    runs = list_runs(folder)
    if not runs:
        print("No runs yet in this folder.")
        return 0
    print(color(f"  {'Run id':<26}{'Date':<22}{'Files':>6}", "1"))
    for run in runs:
        status = ""
        if run.undone:
            status = color("  undone", "90")
        elif not run.finished:
            status = color("  interrupted", "33")
        print(f"  {run.run_id:<26}{run.date:<22}{len(run.moves):>6}{status}")
    print(color("\n  Undo one run:  fo undo --run <run id>", "90"))
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    folder = get_safe_folder(args)
    organizer = Organizer(Config.load())
    options = replace(get_options(args), min_age=WATCH_WAIT)
    reported = set()  # files that could not be moved: each one is shown once, not at every check
    print(f"Watching {folder}\nNew files are organized automatically. Press Ctrl+C to stop.")
    try:
        while True:
            plan = organizer.plan(folder, options)
            if plan.actions:
                result = organizer.execute(plan)
                for action in result.moved:
                    print(f"  {datetime.now():%H:%M:%S}  {action.src.name}  ->  {rel(action.dest, folder)}")
                for action, message in result.errors:
                    if action.src not in reported:
                        print(color(f"  Not moved: {action.src.name} - {message}", "31"))
                        reported.add(action.src)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


def cmd_settings(args: argparse.Namespace) -> int:
    path = create_settings_file()
    Config.load(path)  # report mistakes in the file right away
    print(f"Your settings file: {path}")
    if not args.path_only:
        open_with_system(path)
    return 0


def cmd_gui(args: argparse.Namespace) -> int:
    from .gui import run_gui

    run_gui(str(Path(args.folder).expanduser().resolve()) if args.folder else None)
    return 0


# ---- argument parser ---------------------------------------------------------------------------
def seconds(text: str) -> float:
    value = float(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be more than 0")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fo", description="File Organizer: sorts a folder by file type, safely, with undo.",
        epilog="examples:\n"
               "  fo p                  preview the current folder\n"
               "  fo o ~/Downloads -r   organize Downloads, including sub-folders\n"
               "  fo u                  undo the last run",
        formatter_class=lambda prog: argparse.RawDescriptionHelpFormatter(prog, max_help_position=30))
    parser.add_argument("-V", "--version", action="version", version=f"File Organizer {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="<command>")

    def command(name: str, aliases: list[str], help_text: str, func, folder: bool = True):
        p = commands.add_parser(name, aliases=aliases, help=help_text, description=help_text)
        if folder:
            p.add_argument("folder", nargs="?", default=".", help="folder (default: current folder)")
        p.set_defaults(func=func)
        return p

    def sorting_options(p: argparse.ArgumentParser) -> None:
        p.add_argument("-r", "--recursive", action="store_true", help="include sub-folders")
        p.add_argument("-d", "--by-date", action="store_true", help="add Year/Month folders")
        p.add_argument("-n", "--no-duplicates", action="store_true", help="don't look for duplicates")
        p.add_argument("-f", "--force", action="store_true", help="allow risky folders (home, drive root...)")

    sorting_options(command("preview", ["p"], "show what would happen (nothing is moved)", cmd_preview))
    p = command("organize", ["o"], "organize the folder (asks before moving)", cmd_organize)
    sorting_options(p)
    p.add_argument("-y", "--yes", action="store_true", help="don't ask for confirmation")
    p = command("undo", ["u"], "undo the last run", cmd_undo)
    p.add_argument("--run", help="undo this run instead (id from 'fo history')")
    command("history", ["h"], "list past runs", cmd_history)
    p = command("watch", ["w"], "keep organizing new files until Ctrl+C", cmd_watch)
    sorting_options(p)
    p.add_argument("-i", "--interval", type=seconds, default=5, help="seconds between checks (default 5)")
    p = command("settings", ["s"], "open your settings file", cmd_settings, folder=False)
    p.add_argument("--path-only", action="store_true", help="only print where the file is")
    p = command("gui", [], "open the window", cmd_gui)
    p.set_defaults(folder=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # never crash on unusual file names
    if sys.platform == "win32":
        os.system("")  # turn on colours in the Windows console
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:  # just "fo": show the help
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 130
    except (OSError, ValueError) as exc:
        print(color(f"error: {exc}", "31"), file=sys.stderr)
        return 2
