# Changelog

All notable changes to this project are listed here.

## 1.0.2 (2026-12-30)

Fixes for unusual files, folders and settings.

Sorting:

- A new file is no longer sent to `Duplicates` when its only other copy is in `Duplicates` or
  `Suspicious`.
- A damaged or password-protected archive, or a file dated before 1970, no longer stops the run.
- Linux programs with a version number, such as `libfoo.so.1`, are no longer marked as suspicious.
- A second `backup.tar.gz` is named `backup (1).tar.gz`, not `backup.tar (1).gz`.

Safety:

- App folders, and folders that contain your home folder, are refused unless you use `--force`.

Settings and commands:

- `ignore`, `protect` and `applies_to` accept a single text, such as `"*.bak"`. Before, this could
  make the organizer ignore every file.
- Settings files saved as "UTF-8 with BOM" can be read.
- `fo undo` and `fo history` report a mistyped folder.
- `fo watch` shows the files it could not move, and refuses an interval of 0 or less.

## 1.0.1 (2026-12-28)

A more reliable undo, and fewer surprises when sorting.

Undo:

- A run that is cut short (program killed, power cut) can now be undone.
- Files that are open in another program no longer leave an extra copy behind, and undo can be run
  again to finish the job.
- Undo never touches files outside the organized folder, and ignores damaged history files.
- The last 1,000 runs are kept, instead of 100.

Sorting:

- Shortcuts stay where they are.
- Apps and saved web pages stay whole. Hidden Windows folders are left alone in sub-folder mode.
- Arabic file names are no longer marked as suspicious.
- One project file, such as `requirements.txt`, no longer blocks the whole folder.
- `.ini` files are recognised as `Code`.

Other:

- Watch mode no longer reads organized files again on every check.
- Online-only OneDrive files are no longer read when looking for duplicates.
- `scripts/test_drive.py` keeps existing folders and reports.

## 1.0.0 (2026-12-20)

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
