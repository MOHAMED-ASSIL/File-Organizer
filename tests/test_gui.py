import unittest

from helpers import PDF, PNG, TempFolder

from file_organizer import Organizer

try:
    import tkinter as tk
    tk.Tk().destroy()
    HAS_SCREEN = True
except Exception:  # no screen (e.g. a server)
    HAS_SCREEN = False


@unittest.skipUnless(HAS_SCREEN, "needs a screen")
class Window(TempFolder):
    def test_preview_table_and_ticks(self):
        from file_organizer.gui import App

        app = App(str(self.root))
        app.withdraw()
        self.addCleanup(app.destroy)
        self.make("a.pdf", PDF)
        self.make("b.png", PNG)
        app.show_plan(Organizer().plan(self.root))
        self.assertEqual(len(app.tree.get_children()), 2)
        app.set_ticked(0, False)
        self.assertEqual(app.ticked, [False, True])
        app.toggle_all()   # not all ticked -> tick all
        self.assertEqual(app.ticked, [True, True])
        app.toggle_all()   # all ticked -> untick all
        self.assertEqual(app.ticked, [False, False])

    def test_organize_needs_a_fresh_preview_after_changing_options(self):
        from unittest import mock

        from file_organizer.gui import App

        app = App(str(self.root))
        app.withdraw()
        self.addCleanup(app.destroy)
        self.make("a.pdf", PDF)
        app.show_plan(Organizer().plan(self.root))
        app.by_date.set(True)
        with mock.patch("file_organizer.gui.messagebox") as box:
            app.organize()
        self.assertIn("Preview again", box.showinfo.call_args[0][1])
        self.assertEqual(self.files(), ["a.pdf"])


if __name__ == "__main__":
    unittest.main()
