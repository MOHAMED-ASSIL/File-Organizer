# File Organizer

[![CI](https://github.com/MOHAMED-ASSIL/File-Organizer/actions/workflows/ci.yml/badge.svg)](https://github.com/MOHAMED-ASSIL/File-Organizer/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)

A safe, simple tool that sorts a messy folder (such as Downloads or Desktop) into tidy
sub-folders by file type. It has a command line (`fo`) and a desktop window.

**Safe by design:** you see a preview first. Nothing is ever overwritten or deleted, and
your runs can be undone (the last 1,000 are remembered).

![The File Organizer window](docs/screenshot.png)

## Features

- **Sorts by type** into `Images`, `Videos`, `Audio`, `Documents` (PDF, Word, Spreadsheets,
  Presentations, Text, Ebooks), `Archives`, `Programs`, `Code` and `Other`.
- **Recognises files without an extension** from their content: `attachment` becomes
  `Documents/PDF/attachment.pdf`.
- **Puts screenshots in their own folder**, `Images/Screenshots`.
- **Finds duplicates:** exact copies go to `Duplicates`, and the original stays in its normal place.
- **Catches disguised programs:** `cute_cat.jpg` that is really a program, or `movie.mp4.exe`,
  goes to `Suspicious` with a warning.
- **Never moves what it shouldn't:**
  - SSH keys, certificates, password vaults and `.env` files
  - software projects in sub-folders (with `.git`, `package.json`, ...)
  - apps (a program with its `.dll` files, or a macOS `.app`)
  - saved web pages (`page.html` with its `page_files` folder)
  - shortcuts, hidden files and unfinished downloads
- **Refuses risky folders**, such as your home folder, a system folder, an app or a project with
  `.git`, unless you insist.
- **Sorts by date (optional)** into `Year/Month` folders, using the date a photo was *taken*.
- **Includes sub-folders (optional)** and removes the folders left empty.
- **Watch mode** organizes new files as they arrive.
- **Undo** puts any run back exactly as it was.
- **Your own folders and rules** can be added in a small settings file.

It uses only the Python standard library, so there is nothing else to install.

## Install

You need [Python 3.10 or newer](https://www.python.org/downloads/).

```bash
git clone https://github.com/MOHAMED-ASSIL/File-Organizer.git
cd File-Organizer
pip install .
```

This installs the `fo` command. On Windows you can also double-click **`File Organizer.bat`**
to open the window, even without installing.

## Command line

Go into the folder you want to tidy, then use a short command:

```bash
cd Downloads
fo p        # preview: shows where every file would go, moves nothing
fo o        # organize (asks before moving)
fo u        # undo the last run
```

| Command | Short | What it does |
|---|---|---|
| `fo preview [folder]` | `fo p` | Show where each file would go. Nothing is moved. |
| `fo organize [folder]` | `fo o` | Organize the folder. Asks first; `-y` skips the question. |
| `fo undo [folder]` | `fo u` | Undo the last run. `--run <id>` undoes an older one. |
| `fo history [folder]` | `fo h` | List past runs and their ids. |
| `fo watch [folder]` | `fo w` | Keep organizing new files until you press Ctrl+C. |
| `fo settings` | `fo s` | Open your settings file. |
| `fo gui [folder]` | | Open the window. |

`[folder]` is optional and defaults to the current folder (`fo gui` starts with Downloads).

Options for `preview`, `organize` and `watch`:

| Option | Meaning |
|---|---|
| `-r`, `--recursive` | Include files inside sub-folders |
| `-d`, `--by-date` | Add `Year/Month` folders |
| `-n`, `--no-duplicates` | Don't look for duplicates |
| `-f`, `--force` | Allow risky folders such as your home folder, a drive root or an app |

`organize` also accepts `-y` (don't ask), and `watch` accepts `-i <seconds>` (time between checks, 5 by
default).

Files that are open in another program may be locked. They stay where they are, and `organize`,
`watch` and `undo` list them. Close the file and run the command again to finish.

Example:

```text
> fo p

  Archives                            1
  Documents/PDF                      27
  Documents/Word                      2
  Images                              1
  Programs                            5
  Total                              36   (863.0 MB)

  Where each file goes:
    attachment  ->  Documents/PDF/attachment.pdf  (content is PDF, added .pdf)
    Lecture 5.pdf  ->  Documents/PDF/Lecture 5.pdf
    setup.exe  ->  Programs/setup.exe
    ...

  Preview only - nothing was moved. To do it, run 'fo organize' with the same folder and options.
```

## Desktop window

Run `fo gui`, or double-click `File Organizer.bat`.

1. Choose a folder and click **Preview**.
2. Untick any file you want to leave where it is. Click the ☑ header to tick or untick everything.
3. Click **Organize**. Use **Undo last run** to put things back.

## Your own folders and rules

`fo settings` opens a small JSON file. Whatever you add there is used on top of the built-in
settings:

```json
{
  "categories": { "Design": ["fig", "sketch", "xd"] },
  "rules": [
    { "name": "Invoices", "pattern": "invoice|receipt", "category": "Documents/Invoices" }
  ],
  "ignore": ["*.bak"],
  "protect": ["*.secret"]
}
```

- **categories:** a folder and the extensions that go there. Use `/` for sub-folders.
- **rules:** files whose **name** matches `pattern` go to `category`. The pattern is a regular
  expression and is not case-sensitive. To limit a rule to one type, add
  `"applies_to": ["Images"]`.
- **ignore:** files the organizer never touches.
- **protect:** extra files that are never moved.

## How it works

Organizing happens in two separate steps, which makes the preview and undo possible:

1. **Plan** (read only). Every file is classified in this order:
   1. Protected? Keys and credentials stay where they are.
   2. Suspicious? A disguised program goes to `Suspicious`.
   3. Type: from the extension, or from the file's first bytes when the extension is missing or
      unknown.
   4. Name rules: for example, `Screenshot ...` goes to `Images/Screenshots`.

   Duplicates are then found by comparing size, then a hash of the first 64 KB, then a SHA-256
   hash of the whole file.
2. **Execute.** The files are moved, never overwritten (`name (1).ext` is used if needed). Every
   move is recorded in a small journal in a hidden `.file_organizer` folder, and undo replays it
   backwards.

## Project structure

```
file_organizer/
  config.py       built-in categories, rules and protected files; loads your settings
  classifier.py   decides where ONE file goes (the 4 steps above)
  duplicates.py   finds identical files
  metadata.py     reads the date a photo was taken (EXIF)
  history.py      journal of every run, and undo
  organizer.py    plans and performs the moves for a whole folder
  safety.py       decides what must be left alone (projects, apps, hidden files...)
  files.py        small helpers to move files without overwriting anything
  cli.py          the `fo` command
  gui.py          the desktop window
tests/            automated tests
scripts/
  test_drive.py   safely try the organizer on a COPY of one of your folders
  benchmark.py    measures speed on thousands of files
```

## Development

```bash
pip install -e .                       # install in editable mode
python -m unittest discover -s tests   # run the tests
python scripts/test_drive.py           # try it on a copy of a real folder, with safety checks
```

The tests run automatically on Windows, macOS and Linux (Python 3.10 to 3.14) through GitHub
Actions.

Speed: roughly 2,000 files per second to plan and 1,300 per second to move, measured on a Windows
laptop with `scripts/benchmark.py`. The first scan of brand-new files can be much slower because of
antivirus checks.

## Limitations

- If the folder you choose contains a file such as `package.json` but no `.git`, it is sorted
  normally, because that file may just be a download.
- It sorts by file **type** and **name**, not by what a document is about.
- The suspicious-file check catches common tricks. It is not an antivirus.
- Windows apps are recognised by `.dll` files next to the program. In sub-folder mode, the files of any
  other app folder are sorted like ordinary downloads.
- Photo dates are read from JPEG and TIFF-based files. Other files use their file date.

## License

[MIT](LICENSE)
