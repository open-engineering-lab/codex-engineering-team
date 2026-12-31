"""Windowed entry point. The unattended test accepts no destination."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import install
import setup_gui


def self_test(window):
    window.withdraw()
    setup_gui.Setup(window)
    window.update_idletasks()
    with TemporaryDirectory(prefix="cet-test-") as temp:
        target = Path(temp) / "Тест проекта"
        path = str(target)
        setup_gui.execute("install", path, True)
        if target.exists():
            raise RuntimeError("Preview wrote files")
        setup_gui.execute("install", path, False)
        ok, report = setup_gui.execute("doctor", path)
        if not ok:
            raise RuntimeError(report)
        for name in install.inventory():
            if install.read_file(target, name) != install.read_file(install.ROOT, name):
                raise RuntimeError(name)
        setup_gui.execute("uninstall", path, True)
        setup_gui.execute("uninstall", path, False)
        if target.exists() and any(target.iterdir()):
            raise RuntimeError("Incomplete removal")


def main():
    if sys.argv[1:] == ["--self-test"]:
        try:
            window = setup_gui.tk.Tk()
            try:
                self_test(window)
            finally:
                window.destroy()
        except Exception as exc:
            if sys.stderr is not None:
                print(exc, file=sys.stderr)
            return 1
        return 0
    if sys.argv[1:]:
        return 2
    window = setup_gui.tk.Tk()
    setup_gui.Setup(window)
    window.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
