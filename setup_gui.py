"""Bilingual local setup. All file operations go through install.run."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import doctor
import install


def execute(action, path, preview=True):
    if not path.strip():
        raise ValueError("Выберите папку / Select a folder")
    target = Path(path).expanduser().absolute()
    if action == "doctor":
        return doctor.diagnose(target)
    if action not in ("install", "uninstall"):
        raise ValueError(action)
    output = StringIO()
    with redirect_stdout(output):
        install.run(action, target, preview)
    if preview:
        output.write("\n" + "\n".join([*install.inventory(), install.RECEIPT]))
    return True, output.getvalue()


class Setup:
    def __init__(self, root):
        self.root = root
        root.title("Codex Engineering Team")
        root.minsize(720, 480)
        self.lang = tk.StringVar(value="RU")
        self.path = tk.StringVar()
        self.action = tk.StringVar(value="install")
        self.labels = []
        bar = tk.Frame(root, bg="#12334a", padx=24, pady=16)
        bar.pack(fill="x")
        tk.Label(bar, text="Codex Engineering Team", bg="#12334a", fg="white",
                 font=("TkDefaultFont", 16, "bold")).pack(side="left")
        lang = ttk.Combobox(bar, state="readonly", width=5, values=("RU", "EN"),
                            textvariable=self.lang)
        lang.pack(side="right")
        lang.bind("<<ComboboxSelected>>", self.refresh)
        body = ttk.Frame(root, padding=(24, 16))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(4, weight=1)
        self.label(ttk.Label(body), "Папка проекта", "Project folder").grid(sticky="w")
        ttk.Entry(body, textvariable=self.path, width=52).grid(row=1, column=0, sticky="ew", pady=8)
        self.label(ttk.Button(body, command=self.browse), "Обзор…", "Browse…").grid(
            row=1, column=1, padx=(10, 0))
        modes = ttk.Frame(body)
        modes.grid(row=2, columnspan=2, sticky="ew", pady=6)
        for key, ru, en in (("install", "Установка", "Install"),
                            ("uninstall", "Удаление", "Uninstall")):
            self.label(ttk.Radiobutton(modes, variable=self.action, value=key),
                       ru, en).pack(side="left", padx=(0, 18))
        self.label(ttk.Button(modes, command=lambda: self.run("doctor")),
                   "Проверить установку", "Check installation").pack(side="right")
        self.hint = ttk.Label(body, foreground="#415b70")
        self.hint.grid(row=3, columnspan=2, sticky="w", pady=6)
        self.log = ScrolledText(body, width=78, height=14, state="disabled", wrap="word",
                                bg="#f0f5f8", fg="#15354a", relief="flat", padx=12, pady=10)
        self.log.grid(row=4, columnspan=2, sticky="nsew")
        foot = ttk.Frame(body)
        foot.grid(row=5, columnspan=2, sticky="ew", pady=(15, 0))
        self.status = ttk.Label(foot)
        self.status.pack(side="left")
        self.apply = ttk.Button(foot, command=lambda: self.run("apply"), width=16)
        self.apply.pack(side="right")
        self.label(ttk.Button(foot, command=lambda: self.run("preview")),
                   "Предпросмотр", "Preview").pack(side="right", padx=10)
        for variable in (self.path, self.action):
            variable.trace_add("write", self.refresh)
        self.refresh()

    def label(self, widget, ru, en):
        self.labels.append((widget, ru, en))
        return widget

    def tr(self, ru, en):
        return ru if self.lang.get() == "RU" else en

    def browse(self):
        folder = filedialog.askdirectory(parent=self.root, mustexist=True)
        if folder:
            self.path.set(folder)

    def refresh(self, *_):
        for widget, ru, en in self.labels:
            widget.configure(text=self.tr(ru, en))
        adding = self.action.get() == "install"
        self.apply.configure(state="disabled", text=self.tr("Установить", "Install")
                             if adding else self.tr("Удалить", "Uninstall"))
        self.hint.configure(text=self.tr("Укажите пустую или новую папку и нажмите «Предпросмотр».",
                                         "Choose an empty or new folder and click Preview.")
                            if adding else self.tr("Удаление доступно только для неизменённого комплекта.",
                                                   "Only an unchanged installation can be removed."))
        self.show("", "")

    def show(self, status, report, ok=True):
        self.status.configure(text=status, foreground="#096951" if ok else "#ac3029")
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("1.0", report)
        self.log.configure(state="disabled")

    def run(self, mode):
        action = "doctor" if mode == "doctor" else self.action.get()
        path = self.path.get()
        if mode == "apply":
            if self.apply.instate(["disabled"]):
                return
            title = self.apply.cget("text") + "?"
            if not messagebox.askyesno(title, f"{title}\n{path}", parent=self.root, default="no"):
                return
        self.apply.configure(state="disabled")
        try:
            ok, report = execute(action, path, mode != "apply")
        except (ValueError, OSError, RuntimeError) as exc:
            ok, report = False, str(exc)
        status = self.tr("Готово", "Done") if ok else self.tr("Ошибка", "Error")
        if ok and mode == "preview":
            self.apply.configure(state="normal")
            status = self.tr("Файлы не изменены", "No files changed")
        self.show(status, report, ok)


if __name__ == "__main__":
    window = tk.Tk()
    Setup(window)
    window.mainloop()
