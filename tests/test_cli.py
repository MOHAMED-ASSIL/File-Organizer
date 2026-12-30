import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from helpers import PDF, TempFolder

from file_organizer import cli
from file_organizer.config import settings_path


def run(*args):
    """Run the `fo` command and return (exit code, printed text)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main(list(args))
    return code, out.getvalue()


class Commands(TempFolder):
    def test_preview_organize_undo(self):
        self.make("a.pdf", PDF)
        code, out = run("preview", str(self.root))
        self.assertEqual((code, self.files()), (0, ["a.pdf"]))
        self.assertIn("a.pdf  ->  Documents/PDF/a.pdf", out)
        run("organize", str(self.root), "--yes")
        self.assertEqual(self.files(), ["Documents/PDF/a.pdf"])
        run("undo", str(self.root))
        self.assertEqual(self.files(), ["a.pdf"])

    def test_short_aliases_and_current_folder(self):
        self.make("a.pdf", PDF)
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)
        run("o", "-y")
        self.assertEqual(self.files(), ["Documents/PDF/a.pdf"])
        run("u")
        self.assertEqual(self.files(), ["a.pdf"])

    def test_organize_asks_first(self):
        self.make("a.pdf", PDF)
        with mock.patch("builtins.input", return_value="n"):
            run("o", str(self.root))
        self.assertEqual(self.files(), ["a.pdf"])

    def test_history_shows_run_ids(self):
        self.make("a.pdf", PDF)
        run("o", str(self.root), "-y")
        _, out = run("h", str(self.root))
        run_id = out.splitlines()[1].split()[0]
        self.assertEqual(run("u", str(self.root), "--run", run_id)[0], 0)
        self.assertEqual(self.files(), ["a.pdf"])

    def test_history_shows_interrupted_runs(self):
        self.make("a.pdf", PDF)
        with mock.patch("file_organizer.organizer.move_file", side_effect=KeyboardInterrupt):
            code, _ = run("organize", str(self.root), "--yes")
        self.assertEqual(code, 130)
        self.assertIn("interrupted", run("history", str(self.root))[1])

    def test_watch_moves_new_files(self):
        self.make("a.pdf", PDF, age=60)
        with mock.patch.object(cli.time, "sleep", side_effect=KeyboardInterrupt):
            code, out = run("w", str(self.root))
        self.assertEqual(self.files(), ["Documents/PDF/a.pdf"])
        self.assertIn("Stopped", out)

    def test_watch_reports_a_locked_file_once(self):
        self.make("a.pdf", PDF, age=60)
        with mock.patch("file_organizer.organizer.move_file", side_effect=PermissionError("locked")), \
                mock.patch.object(cli.time, "sleep", side_effect=[None, KeyboardInterrupt]):  # two checks
            _, out = run("w", str(self.root))
        self.assertEqual(out.count("Not moved: a.pdf"), 1)

    def test_watch_interval_must_be_positive(self):
        for seconds in ("0", "-1"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit), \
                    mock.patch.object(cli.time, "sleep", side_effect=KeyboardInterrupt):
                run("w", str(self.root), "-i", seconds)
            self.assertIn("more than 0", err.getvalue())

    def test_mistyped_folder_is_reported(self):
        for command in ("preview", "undo", "history"):
            with self.assertRaisesRegex(SystemExit, "not a folder"):
                run(command, str(self.root / "typo"))

    def test_settings_file_is_created_and_used(self):
        code, out = run("settings", "--path-only")
        self.assertTrue(settings_path().exists())
        data = json.loads(settings_path().read_text(encoding="utf-8"))
        data["categories"] = {"Papers": ["pdf"]}
        settings_path().write_text(json.dumps(data), encoding="utf-8")
        self.make("a.pdf", PDF)
        run("o", str(self.root), "-y")
        self.assertEqual(self.files(), ["Papers/a.pdf"])

    def test_settings_file_with_bom(self):  # an invisible mark some Windows editors add
        settings_path().parent.mkdir(parents=True)
        settings_path().write_text('{"categories": {"Papers": ["pdf"]}}', encoding="utf-8-sig")
        self.make("a.pdf", PDF)
        run("o", str(self.root), "-y")
        self.assertEqual(self.files(), ["Papers/a.pdf"])

    def test_no_command_shows_help(self):
        code, out = run()
        self.assertEqual(code, 0)
        self.assertIn("preview (p)", out)

    def test_settings_mistakes_are_explained(self):
        settings_path().parent.mkdir(parents=True)
        settings_path().write_text('{"rules": [{"name": "x", "category": "X"}]}', encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, _ = run("p", str(self.root))
        self.assertEqual(code, 2)
        self.assertIn("missing the key 'pattern'", err.getvalue())
        settings_path().write_text('{"rules": [', encoding="utf-8")  # broken JSON
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(run("p", str(self.root))[0], 2)

    def test_refuses_risky_folders(self):
        with self.assertRaises(SystemExit):
            run("p", Path(self.root.anchor).as_posix())
        (self.root / ".git").mkdir()
        with self.assertRaises(SystemExit):
            run("p", str(self.root))
        self.assertEqual(run("p", str(self.root), "--force")[0], 0)


if __name__ == "__main__":
    unittest.main()
