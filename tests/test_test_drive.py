import sys
import unittest
from pathlib import Path

from helpers import EXE, PDF, PNG, TempFolder

from file_organizer import Options

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import test_drive  # noqa: E402


class TestDriveTool(TempFolder):
    def test_full_run_passes_and_original_is_untouched(self):
        self.make("a.pdf", PDF)
        self.make("b.png", PNG)
        self.make("b copy.png", PNG)
        self.make("cat.jpg", EXE)
        self.make("sub/c.mp3")
        original = test_drive.snapshot(self.root)
        drive = test_drive.run(self.root, Options(recursive=True), ask=lambda q: True,
                               pause=lambda m: None, show=lambda p: None, say=lambda m: None)
        self.assertTrue(drive.passed, [c.problems for c in drive.checks])
        self.assertEqual(test_drive.snapshot(self.root), original)
        self.assertIn("PASS", drive.report.read_text(encoding="utf-8"))

    def test_existing_copy_and_report_are_kept(self):
        self.make("a.pdf", PDF)
        old_copy = self.root.with_name("work (test copy)")
        old_copy.mkdir()
        (old_copy / "mine.txt").write_text("keep me")
        old_report = self.root.with_name("work - test report.html")
        old_report.write_text("keep me")
        drive = test_drive.run(self.root, Options(), ask=lambda q: True,
                               pause=lambda m: None, show=lambda p: None, say=lambda m: None)
        self.assertTrue(drive.passed, [c.problems for c in drive.checks])
        self.assertEqual((old_copy / "mine.txt").read_text(), "keep me")
        self.assertEqual(old_report.read_text(), "keep me")

    def test_checks_catch_problems(self):
        before = {"a.pdf": "h1", "b.png": "h2"}
        self.assertTrue(test_drive.check_nothing_lost(before, {"x/a.pdf": "h1", "y/b.png": "h2"}).passed)
        self.assertFalse(test_drive.check_nothing_lost(before, {"x/a.pdf": "h1"}).passed)
        self.assertEqual(len(test_drive.check_restored(before, {"a.pdf": "h1", "z/b.png": "h2"}).problems), 2)


if __name__ == "__main__":
    unittest.main()
