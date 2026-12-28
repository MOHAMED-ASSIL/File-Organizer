# Changelog

All notable changes to this project are listed here.

## Unreleased

- Fixed: when a file could not be put back (for example, because it was open), undo can now be
  run again to finish the job.
- Fixed: a file that is open in another program no longer leaves an extra copy behind when it
  cannot be moved.
- Fixed: a run that is cut short (program killed, power cut) can now be undone. `fo history` shows
  it as "interrupted".
- Faster: files that are already organized are only read when a new file has the same size. Watch
  mode no longer re-reads them on every check.
- Fixed: organized files that are online-only (OneDrive) are no longer read, which could download
  them. They are therefore not compared when looking for duplicates.
- Security: undo refuses a history file that points outside the organized folder, for example on a
  USB stick that someone else prepared.
- Fixed: sub-folder mode no longer splits up apps (a program with its libraries, or a macOS `.app`).
- Fixed: a saved web page and its folder stay together.
- Fixed: `scripts/test_drive.py` no longer deletes an existing test copy or overwrites an old report.
- Fixed: a damaged history file no longer stops `fo undo` and `fo history` from working.
- Fixed: shortcuts (`.lnk`, `.url`) stay where they are, and `.ini` files are recognised as `Code`.
- Fixed: Arabic file names are no longer marked as suspicious because of invisible
  direction marks.
- Fixed: a single project file such as `requirements.txt` in Downloads no longer blocks the whole
  folder.
- The last 1,000 runs can be undone instead of 100, since watch mode can add many.

## 1.0.0

First release.

- Sorts files by type, using the extension or the file's content when the extension is missing.
- Puts screenshots in `Images/Screenshots`.
- Moves exact duplicates to `Duplicates`.
- Moves disguised programs to `Suspicious`.
- Protects keys and credentials, and leaves software projects, hidden files and unfinished downloads alone.
- Optional sorting by date (`Year/Month`, using the photo's date taken).
- Optional sub-folder mode.
- Watch mode.
- Preview before moving, and undo of any run.
- User settings file for custom folders, rules, ignore and protect lists.
- `fo` command with short aliases, and a desktop window.
