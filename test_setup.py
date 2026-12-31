"""Offline tests in disposable directories. Tk windows stay hidden."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import doctor
import install

try:
    import setup_gui
except ImportError:
    setup_gui = None


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.target = Path(temp.name) / "Проект 1"

    def test_diagnostics(self):
        cli = [sys.executable, "-B", doctor.__file__, str(self.target)]
        self.assertEqual(subprocess.run(cli, capture_output=True).returncode, 1)
        self.assertFalse(self.target.exists())
        install.run("install", self.target, False)
        snapshot = {p: p.stat().st_mtime_ns for p in self.target.rglob("*")}
        self.assertEqual(subprocess.run(cli, capture_output=True).returncode, 0)
        self.assertEqual(snapshot, {p: p.stat().st_mtime_ns for p in self.target.rglob("*")})
        (self.target / "AGENTS.md").write_bytes(b"edited")
        self.assertFalse(doctor.diagnose(self.target)[0])
        with self.assertRaises(ValueError):
            install.run("uninstall", self.target, False)
        self.assertEqual((self.target / "AGENTS.md").read_bytes(), b"edited")
        (self.target / install.RECEIPT).write_bytes(b"{}")
        self.assertIn("Invalid receipt", doctor.diagnose(self.target)[1])

    @unittest.skipUnless(setup_gui, "Tkinter unavailable")
    def test_hidden_window(self):
        try:
            root = setup_gui.tk.Tk()
        except setup_gui.tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        ui = setup_gui.Setup(root)
        ui.run("preview")
        self.assertTrue(ui.apply.instate(["disabled"]))
        ui.path.set(str(self.target))
        ui.run("preview")
        self.assertFalse(self.target.exists())
        self.assertFalse(ui.apply.instate(["disabled"]))
        ui.path.set(str(self.target.parent))
        self.assertTrue(ui.apply.instate(["disabled"]))
        ui.path.set(str(self.target))
        ui.lang.set("EN")
        ui.refresh()
        self.assertEqual(ui.apply.cget("text"), "Install")
        ui.run("preview")
        with patch.object(setup_gui.messagebox, "askyesno", side_effect=[False, True, True]):
            ui.apply.invoke()
            self.assertFalse(self.target.exists())
            ui.apply.invoke()
            ui.run("doctor")
            self.assertEqual(ui.status.cget("text"), "Done")
            ui.action.set("uninstall")
            self.assertTrue(ui.apply.instate(["disabled"]))
            ui.run("preview")
            ui.apply.invoke()
            self.assertFalse(any(self.target.iterdir()))


if __name__ == "__main__":
    unittest.main()
