import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from app_server import find_codex


class ResolutionTests(unittest.TestCase):
    def test_discovery_with_missing_or_stale_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            name = "codex.exe" if os.name == "nt" else "codex"
            exe = bin_dir / name
            exe.touch()
            exe.chmod(0o700)
            with patch.dict(os.environ, {"PATH": str(bin_dir)}, clear=True):
                self.assertEqual(find_codex(root), exe)
                (root / "codex-executable.txt").write_text(str(root / name))
                self.assertEqual(find_codex(root), exe)
            with patch.dict(os.environ, {"PATH": ".", "CODEX_APP_RUNTIME_CLI_PATH": str(exe)}, clear=True):
                self.assertEqual(find_codex(root), exe)
            with patch.dict(os.environ, {"PATH": "."}, clear=True):
                with self.assertRaises(RuntimeError):
                    find_codex(root)
