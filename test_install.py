"""Run with python -B -m unittest test_install."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().with_name("install.py")


class InstallerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve() / "Demo project"

    def cli(self, action, *flags, success=True):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", SCRIPT, action, self.project, *flags],
            capture_output=True, encoding="utf8",
        )
        self.assertEqual(result.returncode, 0 if success else 2, result.stderr)

    def test_roundtrip(self):
        self.cli("install", "--dry-run")
        self.assertFalse(self.project.exists())
        self.project.mkdir()
        self.cli("install")
        self.assertEqual(len(list(self.project.glob(".codex/agents/*.toml"))), 15)
        self.assertEqual(len(list(self.project.glob(".agents/skills/*/SKILL.md"))), 10)
        note = self.project / ".agents/notes.txt"
        note.write_bytes(b"mine")
        self.cli("uninstall", "--dry-run")
        self.assertTrue((self.project / "check.py").exists())
        self.cli("uninstall")
        self.assertEqual(note.read_bytes(), b"mine")
        self.assertEqual(set(self.project.rglob("*")), {note, note.parent})

    def test_no_overwrite_or_partial_removal(self):
        self.cli("install")
        changed = self.project / "AGENTS.md"
        changed.write_bytes(b"custom")
        self.cli("install", success=False)
        before = set(self.project.rglob("*"))
        self.cli("uninstall", success=False)
        self.assertEqual(before, set(self.project.rglob("*")))
        self.assertEqual(changed.read_bytes(), b"custom")

    def test_untrusted_receipt(self):
        self.cli("install")
        outside = self.project.parent / "notes"
        outside.write_bytes(b"private")
        (self.project / ".codex-engineering-team.json").write_bytes(b'{"../notes":"x"}')
        self.cli("uninstall", success=False)
        self.assertEqual(outside.read_bytes(), b"private")
        self.assertTrue((self.project / "AGENTS.md").exists())


if __name__ == "__main__":
    unittest.main()
