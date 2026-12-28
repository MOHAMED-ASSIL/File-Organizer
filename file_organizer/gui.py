"""The desktop window (tkinter, included with Python).

Layout: folder picker, three options, four buttons, and a preview table where each
file can be unticked. Slow work (analysing, moving) runs in a background thread so
the window never freezes; results come back through a queue checked every 50 ms.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .cli import human_size, open_with_system
from .config import Config, create_settings_file
from .history import list_runs, undo
from .organizer import Options, Organizer, Plan
from .safety import unsafe_folder_reason

TICK, NO_TICK = "☑", "☐"


class App(tk.Tk):
    def __init__(self, folder: str | None = None):
        super().__init__()
        self.title("File Organizer")
        self.geometry("1000x600")
        downloads = Path.home() / "Downloads"
        self.folder = tk.StringVar(value=folder or str(downloads if downloads.is_dir() else Path.home()))
        self.recursive = tk.BooleanVar(value=False)
        self.by_date = tk.BooleanVar(value=False)
        self.duplicates = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Choose a folder and click Preview. "
                                         "Nothing moves until you confirm.")
        self.plan: Plan | None = None
        self.ticked: list[bool] = []
        self.results: queue.Queue = queue.Queue()
        self._build()
        self._check_results()

    def _build(self) -> None:
        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="Folder:").pack(side="left")
        ttk.Entry(top, textvariable=self.folder).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(top, text="Browse…", command=self.browse).pack(side="left")

        bar = ttk.Frame(self, padding=(10, 0, 10, 8))
        bar.pack(fill="x")
        ttk.Checkbutton(bar, text="Include sub-folders", variable=self.recursive).pack(side="left")
        ttk.Checkbutton(bar, text="Sort by date", variable=self.by_date).pack(side="left", padx=12)
        ttk.Checkbutton(bar, text="Find duplicates", variable=self.duplicates).pack(side="left")
        self.buttons = [ttk.Button(bar, text=text, command=cmd) for text, cmd in (
            ("Settings", self.open_settings), ("Undo last run", self.undo_last),
            ("Organize", self.organize), ("Preview", self.preview))]
        for button in self.buttons:
            button.pack(side="right", padx=3)

        table = ttk.Frame(self, padding=(10, 0))
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=("tick", "file", "to", "why"), show="headings")
        for col, title, width in (("tick", TICK, 40), ("file", "File", 300), ("to", "Moves to", 300),
                                  ("why", "Why", 300)):
            self.tree.heading(col, text=title)
            is_tick = col == "tick"
            self.tree.column(col, width=width, stretch=not is_tick, anchor="center" if is_tick else "w")
        self.tree.heading("tick", command=self.toggle_all)
        self.tree.tag_configure("duplicate", foreground="#a06000")
        self.tree.tag_configure("suspicious", foreground="#c62828")
        self.tree.tag_configure("unticked", foreground="#999999")
        self.tree.bind("<Button-1>", self.on_click)
        scroll = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        ttk.Label(self, textvariable=self.status, padding=10).pack(fill="x")

    # ---- background work -------------------------------------------------------------------
    def run_in_background(self, message: str, work, when_done) -> None:
        """Run work() in a thread; call when_done(result) back in the window afterwards."""
        self.status.set(message)
        for button in self.buttons:
            button.state(["disabled"])

        def worker():
            try:
                self.results.put((when_done, work()))
            except Exception as exc:  # shown to the user
                self.results.put((self.show_error, exc))
        threading.Thread(target=worker, daemon=True).start()

    def _check_results(self) -> None:
        while not self.results.empty():
            callback, value = self.results.get()
            for button in self.buttons:
                button.state(["!disabled"])
            callback(value)
        self._timer = self.after(50, self._check_results)

    def show_error(self, exc: Exception) -> None:
        self.status.set("Something went wrong.")
        messagebox.showerror("Error", str(exc))

    def destroy(self) -> None:
        self.after_cancel(self._timer)
        super().destroy()

    # ---- helpers -------------------------------------------------------------------------------
    def browse(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.folder.get())
        if chosen:
            self.folder.set(chosen)

    def chosen_folder(self) -> Path | None:
        folder = Path(self.folder.get()).expanduser()
        if not folder.is_dir():
            messagebox.showerror("Folder not found", f"This is not a folder:\n{folder}")
            return None
        reason = unsafe_folder_reason(folder)
        if reason and not messagebox.askyesno("Are you sure?", f"This is risky because {reason}.\n\n"
                                              "Continue anyway?", icon="warning"):
            return None
        return folder.resolve()

    def options(self) -> Options:
        return Options(recursive=self.recursive.get(), by_date=self.by_date.get(),
                       duplicates=self.duplicates.get())

    # ---- preview table ------------------------------------------------------------------------
    def show_plan(self, plan: Plan) -> None:
        self.plan, self.ticked = plan, [True] * len(plan.actions)
        self.tree.delete(*self.tree.get_children())
        for i, action in enumerate(plan.actions):
            self.tree.insert("", "end", iid=str(i), tags=(action.kind,), values=(
                TICK, action.src.relative_to(plan.root).as_posix(),
                action.dest.relative_to(plan.root).as_posix(), action.reason))
        if not plan.actions:
            self.status.set("Nothing to organize: this folder is already tidy.")
            return
        extras = [f"{n} {label}" for n, label in ((plan.count("duplicate"), "duplicate(s)"),
                                                  (plan.count("suspicious"), "suspicious"),
                                                  (len(plan.protected), "protected")) if n]
        self.status.set(f"{len(plan.actions)} files ({human_size(plan.total_size)})"
                        + (" · " + " · ".join(extras) if extras else "")
                        + ". Click ☑ to leave a file where it is.")

    def set_ticked(self, i: int, value: bool) -> None:
        self.ticked[i] = value
        self.tree.set(str(i), "tick", TICK if value else NO_TICK)
        self.tree.item(str(i), tags=(self.plan.actions[i].kind if value else "unticked",))

    def on_click(self, event) -> None:
        row = self.tree.identify_row(event.y)
        if row and self.tree.identify_column(event.x) == "#1":
            self.set_ticked(int(row), not self.ticked[int(row)])

    def toggle_all(self) -> None:
        if self.plan:
            new_value = not all(self.ticked)
            for i in range(len(self.ticked)):
                self.set_ticked(i, new_value)

    # ---- buttons -------------------------------------------------------------------------------
    def preview(self) -> None:
        folder = self.chosen_folder()
        if folder:
            options = self.options()
            self.run_in_background("Analysing…", lambda: Organizer(Config.load()).plan(folder, options),
                                   self.show_plan)

    def organize(self) -> None:
        if self.plan is None or self.plan.root != Path(self.folder.get()).expanduser().resolve():
            messagebox.showinfo("Organize", "Click Preview first, so you can see what will happen.")
            return
        if self.plan.options != self.options():
            messagebox.showinfo("Organize", "The options changed since the preview. Click Preview again.")
            return
        chosen = [a for a, ticked in zip(self.plan.actions, self.ticked, strict=True) if ticked]
        if not chosen:
            messagebox.showinfo("Organize", "No files are ticked.")
            return
        if not messagebox.askyesno("Organize", f"Move {len(chosen)} file(s)?\nYou can undo this afterwards."):
            return
        plan = Plan(self.plan.root, self.plan.options, chosen)

        def done(result) -> None:
            self.plan = None
            self.tree.delete(*self.tree.get_children())
            self.status.set(f"Moved {len(result.moved)} file(s). Use 'Undo last run' to put them back.")
            if result.errors:
                messagebox.showwarning("Some files were not moved",
                                       "\n".join(f"{a.src.name}: {msg}" for a, msg in result.errors[:15]))
        self.run_in_background("Moving files…", lambda: Organizer(Config.load()).execute(plan), done)

    def undo_last(self) -> None:
        folder = Path(self.folder.get()).expanduser().resolve()
        runs = [r for r in list_runs(folder) if not r.undone and r.moves]
        if not runs:
            messagebox.showinfo("Undo", "There is nothing to undo in this folder.")
            return
        last = runs[0]
        if not messagebox.askyesno("Undo", f"Put back the {len(last.moves)} file(s) moved on {last.date}?"):
            return

        def done(result) -> None:
            self.plan = None
            self.tree.delete(*self.tree.get_children())
            self.status.set(f"Put back {result.restored} file(s).")
            if result.errors:
                messagebox.showwarning("Undo", "\n".join(result.errors[:15]))
        self.run_in_background("Putting files back…", lambda: undo(folder), done)

    def open_settings(self) -> None:
        path = create_settings_file()
        open_with_system(path)
        self.status.set(f"Settings opened: {path}. Save the file, then click Preview again.")


def run_gui(folder: str | None = None) -> None:
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on high-resolution Windows screens
    except (AttributeError, OSError):
        pass
    App(folder).mainloop()
