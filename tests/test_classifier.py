import unittest
import zipfile
import zlib
from unittest import mock

from helpers import EXE, LINUX_PROGRAM, MAC_PROGRAM, PDF, PNG, PRIVATE_KEY, TempFolder, word_file

from file_organizer import Config
from file_organizer.classifier import Classifier, detect_type


class Classify(TempFolder):
    def setUp(self):
        super().setUp()
        self.classifier = Classifier(Config())

    def check(self, name: str, data: bytes = b"hello"):
        return self.classifier.classify(self.make(name, data))

    # ---- type ----
    def test_by_extension(self):
        self.assertEqual(self.check("report.pdf", PDF).category, "Documents/PDF")
        self.assertEqual(self.check("song.MP3").category, "Audio")
        self.assertEqual(self.check("movie.mkv").category, "Videos")
        self.assertEqual(self.check("budget.xlsx").category, "Documents/Spreadsheets")
        self.assertEqual(self.check("backup.7z").category, "Archives")
        self.assertEqual(self.check("main.py").category, "Code")

    def test_by_content_when_extension_is_missing(self):
        result = self.check("attachment", PNG)
        self.assertEqual((result.category, result.new_extension), ("Images", ".png"))

    def test_word_file_without_extension(self):
        self.assertEqual(self.classifier.classify(word_file(self.root / "download")).category,
                         "Documents/Word")

    def test_unreadable_zip_is_still_an_archive(self):
        path = self.root / "attachment"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("mimetype", "application/epub+zip")
        for error in (RuntimeError("password required"), zlib.error("damaged")):
            with mock.patch("zipfile.ZipFile.read", side_effect=error):
                self.assertEqual(self.classifier.classify(path).category, "Archives")

    def test_shortcuts_stay_in_place(self):
        for name in ("Chrome.lnk", "YouTube.url"):
            self.assertEqual(self.check(name, b"[InternetShortcut]").kind, "protected", name)
        self.assertEqual(self.check("invoice.pdf.lnk").kind, "suspicious")

    def test_ini_files_are_code(self):  # like .json and .yaml; the content alone looks like JSON
        result = self.check("settings.ini", b"[main]")
        self.assertEqual((result.category, result.reason), ("Code", "extension .ini"))

    def test_unknown(self):
        self.assertEqual(self.check("blob.qqq", b"\x00\x01\x02").category, "Other")

    def test_text_detection(self):
        self.assertEqual(detect_type(b"<!DOCTYPE html><html>"), ".html")
        self.assertEqual(detect_type(b'{"a": 1}'), ".json")
        self.assertEqual(detect_type(b"plain words"), ".txt")

    # ---- protected ----
    def test_keys_are_protected(self):
        for name in ("id_rsa", "cert.pem", "vault.kdbx", ".env"):
            self.assertEqual(self.check(name, b"secret").kind, "protected", name)
        self.assertEqual(self.check("notes.txt", PRIVATE_KEY).kind, "protected")  # by content
        self.assertEqual(self.check("server.key", b"\x01\x02").kind, "protected")

    def test_keynote_file_is_not_a_key(self):
        path = self.root / "talk.key"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("Index/Document.iwa", b"x")
        self.assertEqual(self.classifier.classify(path).category, "Documents/Presentations")

    # ---- suspicious ----
    def test_disguised_programs(self):
        self.assertEqual(self.check("cat.jpg", EXE).kind, "suspicious")
        self.assertEqual(self.check("song.mp3", MAC_PROGRAM).kind, "suspicious")

    def test_name_tricks(self):
        for name in ("invoice.pdf.exe", "invoice\u202efdp.exe", "photo.jpg          .exe"):
            self.assertEqual(self.check(name, EXE).kind, "suspicious", name)

    def test_arabic_names_are_fine(self):
        for mark in "\u200e\u200f":
            self.assertEqual(self.check(f"{mark}cv.pdf", PDF).category, "Documents/PDF")

    def test_normal_programs_are_fine(self):
        self.assertEqual(self.check("setup.exe", EXE).category, "Programs")
        self.assertEqual(self.check("notes.txt", b"MZ is a band").kind, "move")
        self.assertEqual(self.check("slides.ppt.pdf", PDF).kind, "move")
        for name in ("libfoo.so.1", "tool-1.2.3"):  # ends with a version number
            self.assertEqual(self.check(name, LINUX_PROGRAM).kind, "move", name)

    # ---- name rules ----
    def test_screenshots(self):
        for name in ("Screenshot 2024-01-01.png", "Screen Shot 2023-05-02 at 10.00.png",
                     "Capture d'écran 2024.png"):
            self.assertEqual(self.check(name, PNG).category, "Images/Screenshots", name)

    def test_rules_only_apply_to_their_type(self):
        self.assertEqual(self.check("screenshot-tool.exe", EXE).category, "Programs")
        self.assertEqual(self.check("Cv.pdf", PDF).category, "Documents/PDF")

    def test_user_settings(self):
        config = Config()
        config.add({"categories": {"Courses/Networks": ["pkt"], "Design": "fig"},
                    "rules": [{"name": "ANUM", "pattern": "anum", "category": "Courses/ANUM"}],
                    "protect": ["*.secret"]})
        classifier = Classifier(config)
        self.assertEqual(classifier.classify(self.make("lab.pkt")).category, "Courses/Networks")
        self.assertEqual(classifier.classify(self.make("Chapter1_ANUM.pdf", PDF)).category, "Courses/ANUM")
        self.assertEqual(classifier.classify(self.make("a.secret")).kind, "protected")
        self.assertEqual(classifier.classify(self.make("logo.fig")).category, "Design")

    def test_user_settings_accept_a_single_text(self):  # "*.bak" instead of ["*.bak"]
        config = Config()
        config.add({"ignore": "*.bak", "protect": "*.secret",
                    "rules": [{"pattern": "trip", "category": "Trips", "applies_to": "Images"}]})
        self.assertEqual((config.ignore, config.protect[-1]), (["*.bak"], "*.secret"))
        self.assertEqual(Classifier(config).classify(self.make("trip.png", PNG)).category, "Trips")

    def test_user_category_takes_over_an_extension(self):
        config = Config()
        config.add({"categories": {"Papers": [".PDF"]}})
        self.assertEqual(Classifier(config).classify(self.make("a.pdf", PDF)).category, "Papers")


if __name__ == "__main__":
    unittest.main()
