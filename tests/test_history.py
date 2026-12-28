import errno
import sys
import unittest
from unittest import mock

from helpers import PDF, TempFolder

from file_organizer import Options, Organizer
from file_organizer.history import delete_old_runs, list_runs, move_file, undo


def organize(root, options=None):
    organizer = Organizer()
    return organizer.execute(organizer.plan(root, options or Options()))


class Undo(TempFolder):
    def test_undo_puts_everything_back(self):
        self.make("a.pdf", PDF)
        self.make("sub/b.txt")
        before = self.files()
        organize(self.root, Options(recursive=True))
        result = undo(self.root)
        self.assertEqual((result.restored, self.files()), (2, before))
        self.assertFalse((self.root / "Documents").exists())  # created folders removed
        self.assertIsNone(undo(self.root).run)                 # nothing left to undo

    def test_undo_restores_original_name(self):
        self.make("attachment", PDF)
        organize(self.root)
        undo(self.root)
        self.assertEqual(self.files(), ["attachment"])

    def test_undo_twice_goes_back_two_runs(self):
        self.make("a.pdf", PDF)
        organize(self.root)
        self.make("b.pdf", PDF + b"2")
        organize(self.root)
        undo(self.root)
        undo(self.root)
        self.assertEqual(self.files(), ["a.pdf", "b.pdf"])

    def test_undo_a_chosen_run(self):
        self.make("a.pdf", PDF)
        first = organize(self.root).run_id
        self.make("b.pdf", PDF + b"2")
        organize(self.root)
        undo(self.root, first)
        self.assertEqual(self.files(), ["Documents/PDF/b.pdf", "a.pdf"])
        with self.assertRaises(ValueError):
            undo(self.root, first)  # already undone

    def test_deleted_file_is_reported(self):
        self.make("a.pdf", PDF)
        organize(self.root)
        (self.root / "Documents/PDF/a.pdf").unlink()
        result = undo(self.root)
        self.assertEqual((result.restored, len(result.errors)), (0, 1))
        self.assertIsNone(undo(self.root).run)  # a deleted file does not block older runs

    def test_locked_file_can_be_undone_later(self):
        self.make("a.pdf", PDF)
        self.make("b.pdf", PDF + b"2")
        organize(self.root)

        def move_unless_locked(src, dest):
            if src.name == "a.pdf":
                raise PermissionError(13, "Permission denied")
            move_file(src, dest)

        with mock.patch("file_organizer.history.move_file", move_unless_locked):
            first = undo(self.root)
        self.assertEqual((first.restored, len(first.errors)), (1, 1))
        self.assertEqual(self.files(), ["Documents/PDF/a.pdf", "b.pdf"])

        second = undo(self.root)  # the file is no longer locked
        self.assertEqual((second.restored, second.errors), (1, []))
        self.assertEqual(self.files(), ["a.pdf", "b.pdf"])
        self.assertFalse((self.root / "Documents").exists())
        self.assertIsNone(undo(self.root).run)

    @unittest.skipUnless(sys.platform == "win32", "only Windows locks open files")
    def test_open_file_is_not_copied_by_undo(self):
        moved = self.root / "Documents/PDF/a.pdf"
        self.make("a.pdf", PDF)
        organize(self.root)
        with open(moved, "rb"):
            undo(self.root)
        self.assertEqual(self.files(), ["Documents/PDF/a.pdf"])
        undo(self.root)
        self.assertEqual(self.files(), ["a.pdf"])

    def test_move_to_another_drive(self):
        src = self.make("a.pdf", PDF)
        dest = self.root / "b.pdf"
        other_drive = OSError(errno.EXDEV, "different drive")
        with mock.patch("file_organizer.history.os.rename", side_effect=other_drive):
            move_file(src, dest)
        self.assertEqual((self.files(), dest.read_bytes()), (["b.pdf"], PDF))

    @unittest.skipUnless(sys.platform == "win32", "hidden attribute is Windows only")
    def test_history_folder_is_hidden_on_windows(self):
        self.make("a.pdf", PDF)
        organize(self.root)
        attributes = (self.root / ".file_organizer").stat().st_file_attributes
        self.assertTrue(attributes & 0x2)

    def test_old_runs_are_deleted(self):
        for i in range(3):
            self.make(f"f{i}.pdf", PDF + bytes([i]))
            organize(self.root)
        delete_old_runs(self.root, keep=2)
        self.assertEqual(len(list_runs(self.root)), 2)


if __name__ == "__main__":
    unittest.main()
