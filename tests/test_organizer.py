import ctypes
import os
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from helpers import EXE, PDF, PNG, PRIVATE_KEY, TempFolder, jpeg_with_date

from file_organizer import Options, Organizer, undo
from file_organizer import organizer as organizer_module
from file_organizer.duplicates import Hasher
from file_organizer.metadata import file_date
from file_organizer.safety import is_cloud_only, unsafe_folder_reason


def organize(root, options=None):
    organizer = Organizer()
    plan = organizer.plan(root, options or Options())
    return plan, organizer.execute(plan)


class Basics(TempFolder):
    def test_preview_changes_nothing_then_organize_moves(self):
        self.make("a.pdf", PDF)
        self.make("b.png", PNG)
        plan = Organizer().plan(self.root)
        self.assertEqual(self.files(), ["a.pdf", "b.png"])
        Organizer().execute(plan)
        self.assertEqual(self.files(), ["Documents/PDF/a.pdf", "Images/b.png"])

    def test_skips_system_hidden_and_unfinished_files(self):
        for name in ("movie.mkv.crdownload", "~$draft.docx", ".hidden", "desktop.ini"):
            self.make(name)
        plan = Organizer().plan(self.root)
        self.assertEqual((plan.actions, len(plan.skipped)), ([], 4))

    def test_protected_files_stay(self):
        self.make("id_rsa", PRIVATE_KEY)
        plan, _ = organize(self.root)
        self.assertEqual(self.files(), ["id_rsa"])
        self.assertEqual(len(plan.protected), 1)

    def test_missing_extension_is_added(self):
        self.make("attachment", PNG)
        organize(self.root)
        self.assertEqual(self.files(), ["Images/attachment.png"])

    def test_never_overwrites(self):
        self.make("Documents/PDF/report.pdf", PDF + b"old")
        self.make("report.pdf", PDF + b"new")
        organize(self.root)
        self.assertEqual(self.files(), ["Documents/PDF/report (1).pdf", "Documents/PDF/report.pdf"])

    def test_numbered_name_keeps_tar_gz_together(self):
        self.make("Archives/backup.tar.gz", b"old")
        self.make("backup.tar.gz", b"new")
        organize(self.root)
        self.assertEqual(self.files(), ["Archives/backup (1).tar.gz", "Archives/backup.tar.gz"])

    def test_recently_changed_files_wait(self):
        self.make("fresh.txt")
        self.assertEqual(Organizer().plan(self.root, Options(min_age=60)).actions, [])

    def test_history_is_saved_even_if_interrupted(self):
        self.make("a.pdf", PDF)
        self.make("b.png", PNG)
        organizer = Organizer()
        plan = organizer.plan(self.root)
        real_move = organizer_module.move_file
        calls = []

        def move_then_stop(src, dest):
            if calls:
                raise KeyboardInterrupt  # like pressing Ctrl+C during the second move
            calls.append(src)
            return real_move(src, dest)
        with mock.patch.object(organizer_module, "move_file", side_effect=move_then_stop), \
                self.assertRaises(KeyboardInterrupt):
            organizer.execute(plan)
        undo(self.root)
        self.assertEqual(self.files(), ["a.pdf", "b.png"])

    @unittest.skipUnless(sys.platform == "win32", "only Windows locks open files")
    def test_file_open_in_another_program(self):
        self.make("a.pdf", PDF)
        locked = self.make("b.pdf", PDF + b"2")
        with open(locked, "rb"):
            _, result = organize(self.root)
        self.assertEqual((len(result.moved), len(result.errors)), (1, 1))
        self.assertIn("open in another program", result.errors[0][1])
        self.assertEqual(self.files(), ["Documents/PDF/a.pdf", "b.pdf"])  # no stray copy of b.pdf


class Duplicates(TempFolder):
    def test_original_stays_copies_go_to_duplicates(self):
        self.make("photo.jpg", b"same" * 100, age=1000)
        self.make("photo (1).jpg", b"same" * 100)
        organize(self.root)
        self.assertEqual(self.files(), ["Duplicates/photo (1).jpg", "Images/photo.jpg"])

    def test_copy_of_an_already_organized_file(self):
        self.make("Images/cat.png", PNG)
        self.make("cat-again.png", PNG)
        organize(self.root)
        self.assertIn("Duplicates/cat-again.png", self.files())

    def test_files_in_duplicates_or_suspicious_are_not_originals(self):
        self.make("Duplicates/photo (1).jpg", b"same")
        self.make("photo.jpg", b"same")
        self.make("Suspicious/setup.pdf.exe", EXE)
        self.make("setup.exe", EXE)
        organize(self.root)
        self.assertEqual(self.files(), ["Duplicates/photo (1).jpg", "Images/photo.jpg",
                                        "Programs/setup.exe", "Suspicious/setup.pdf.exe"])

    def test_organized_files_are_only_read_when_needed(self):
        self.make("Videos/a.mp4", b"same size 1")
        self.make("Videos/b.mp4", b"same size 2")
        with mock.patch("file_organizer.duplicates.Hasher.hash", side_effect=AssertionError("read!")):
            Organizer().plan(self.root)                  # no new files
            self.make("new.mp4", b"a different size")
            plan = Organizer().plan(self.root)           # a new file that cannot match them
        self.assertEqual(len(plan.actions), 1)

    def test_suspicious_wins_over_duplicate(self):
        self.make("setup.exe", EXE, age=1000)
        self.make("movie.mp4", EXE)
        organize(self.root)
        self.assertEqual(self.files(), ["Programs/setup.exe", "Suspicious/movie.mp4"])

    def test_can_be_turned_off(self):
        self.make("a.txt", b"same")
        self.make("b.txt", b"same")
        plan = Organizer().plan(self.root, Options(duplicates=False))
        self.assertEqual(plan.count("duplicate"), 0)


class ByDate(TempFolder):
    def test_photo_uses_date_taken(self):
        self.make("beach.jpg", jpeg_with_date("2019:05:17 08:30:00"))
        organize(self.root, Options(by_date=True))
        self.assertEqual(self.files(), ["Images/2019/05/beach.jpg"])

    def test_other_files_use_file_date(self):
        path = self.make("a.txt")
        t = time.mktime((2023, 7, 15, 12, 0, 0, 0, 0, -1))
        os.utime(path, (t, t))
        organize(self.root, Options(by_date=True))
        self.assertEqual(self.files(), ["Documents/Text/2023/07/a.txt"])

    def test_dates_before_1970_do_not_stop_the_run(self):  # Windows cannot convert them
        old = SimpleNamespace(st_mtime=-400 * 86400)
        self.assertIn(file_date(old).year, (1969, 1970))  # depends on the time zone


class SubFolders(TempFolder):
    def test_files_are_pulled_out_and_empty_folders_removed(self):
        self.make("old/stuff/a.mp3")
        self.make("Images/already.png", PNG)  # organized folders are left alone
        organize(self.root, Options(recursive=True))
        self.assertEqual(self.files(), ["Audio/a.mp3", "Images/already.png"])
        self.assertFalse((self.root / "old").exists())

    def test_software_projects_are_left_alone(self):
        self.make("myapp/.git/HEAD", b"ref")
        self.make("myapp/main.py", b"print(1)")
        plan, _ = organize(self.root, Options(recursive=True))
        self.assertEqual(self.files(), ["myapp/.git/HEAD", "myapp/main.py"])
        self.assertEqual(len(plan.protected), 1)


    @unittest.skipUnless(sys.platform == "win32", "hidden attribute is Windows only")
    def test_hidden_folders_are_left_alone(self):
        self.make("private/a.pdf", PDF)
        ctypes.windll.kernel32.SetFileAttributesW(str(self.root / "private"), 0x2)
        self.assertEqual(Organizer().plan(self.root, Options(recursive=True)).actions, [])

    def test_apps_are_left_alone(self):
        self.make("Player/player.exe", EXE)
        self.make("Player/core.dll", EXE + b"2")
        self.make("Player/skins/icon.png", PNG)
        self.make("Tool.app/Contents/icon.png", PNG)
        self.make("installers/setup.exe", EXE + b"3")  # no libraries: only a download
        plan = Organizer().plan(self.root, Options(recursive=True))
        self.assertEqual([a.src.name for a in plan.actions], ["setup.exe"])
        self.assertEqual({(path.name, why) for path, why in plan.protected},
                         {("Player", "app"), ("Tool.app", "app")})

    def test_saved_web_pages_are_left_alone(self):
        self.make("news.html", b"<html>")
        self.make("news_files/logo.png", PNG)
        self.make("recette.htm", b"<html>")
        self.make("recette_fichiers/logo.png", PNG)
        self.make("alone.html", b"<html>")
        self.make("my_files/photo.png", PNG)
        for recursive, moved in ((False, ["alone.html"]), (True, ["alone.html", "photo.png"])):
            with self.subTest(recursive=recursive):
                plan = Organizer().plan(self.root, Options(recursive=recursive))
                self.assertEqual(sorted(a.src.name for a in plan.actions), moved)


class Safety(TempFolder):
    def test_cloud_only_files_are_not_read(self):
        self.assertTrue(is_cloud_only(SimpleNamespace(st_file_attributes=0x400000)))
        self.assertFalse(is_cloud_only(SimpleNamespace()))
        self.make("photo.jpg", b"same")
        self.make("copy.jpg", b"same")
        with mock.patch.object(organizer_module, "is_cloud_only", return_value=True), \
                mock.patch("file_organizer.classifier.read_header", side_effect=AssertionError("read!")):
            plan = Organizer().plan(self.root)
        self.assertEqual(plan.count("duplicate"), 0)  # not read, so not compared

    @unittest.skipUnless(sys.platform == "win32", "online-only files are marked this way on Windows")
    def test_organized_cloud_only_files_are_not_read(self):
        online = self.make("Images/photo.jpg", b"same")
        ctypes.windll.kernel32.SetFileAttributesW(str(online), 0x1000)  # FILE_ATTRIBUTE_OFFLINE
        self.make("photo.jpg", b"same")
        self.make("other.jpg", b"four")
        real_hash, read = Hasher.hash, []

        def record(hasher, path, whole_file):
            read.append(path)
            return real_hash(hasher, path, whole_file)
        with mock.patch.object(Hasher, "hash", record):
            organize(self.root)
        self.assertNotIn(online, read)
        self.assertEqual(self.files(), ["Images/other.jpg", "Images/photo (1).jpg", "Images/photo.jpg"])

    def test_risky_folders(self):
        self.assertIn("root of a drive", unsafe_folder_reason(Path(self.root.anchor)))
        self.assertIn("your home folder", unsafe_folder_reason(Path.home()))
        self.assertIsNotNone(unsafe_folder_reason(Path.home().parent))  # e.g. C:/Users
        self.assertIsNone(unsafe_folder_reason(self.root))
        self.make("package.json", b"{}")
        self.assertIsNone(unsafe_folder_reason(self.root))  # may simply be a download
        (self.root / ".git").mkdir()
        self.assertIn("software project", unsafe_folder_reason(self.root))

    def test_app_folder_is_risky(self):
        self.make("player.exe", EXE)
        self.assertIsNone(unsafe_folder_reason(self.root))  # may simply be an installer
        self.make("core.dll", EXE)
        self.assertIn("app", unsafe_folder_reason(self.root))


if __name__ == "__main__":
    unittest.main()
