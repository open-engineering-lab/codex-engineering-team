import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import optimizer


class InstallationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.home = base / "home"
        self.home.mkdir()
        self.source = base / "source"
        self.source.mkdir()
        self.root = self.home / optimizer.FOLDER
        self.state = self.root / "state"
        self.rules = self.home / "AGENTS.md"
        self.original = b"# User\r\n\r\n## " + "Состав и ответственность".encode() + b"\r\nRole details.\r\n\r\n## Next\r\nKeep this.\r\n"
        self.rules.write_bytes(self.original)
        config = self.home / "config.toml"
        config.write_bytes(b"[mcp_servers.sample]\ncommand='sample'\n")
        self.config = config
        self.roles = {}
        for n in range(15):
            path = self.home / "agents" / f"role{n}.toml"
            path.parent.mkdir(exist_ok=True)
            blob = f'name = "role{n}"\n'.encode()
            path.write_bytes(blob)
            self.roles[path] = blob
        files = {}
        for name in ("optimizer.py", "VERSION", "context-guide.md", "local_ops.py", "metrics.py"):
            (self.source / name).write_bytes(name.encode())
            files[name] = hashlib.sha256(name.encode()).hexdigest()
        optimizer.write_json(self.source / "manifest.json", {"version": "1.0.0", "files": files})

    def test_roundtrip(self):
        optimizer.install(self.home, self.source, self.root, self.state)
        installed = self.rules.read_bytes()
        self.assertIn(b"roles.md", installed)
        self.assertIn(b"Role details.", (self.state / "guides" / "roles.md").read_bytes())
        optimizer.install(self.home, self.source, self.root, self.state)
        self.assertEqual(installed, self.rules.read_bytes())
        user_edit = b"\r\nUser addition.\r\n"
        self.rules.write_bytes(installed + user_edit)
        self.assertEqual(0, optimizer.main(["--home", str(self.home), "rollback"]))
        self.assertEqual(self.original + user_edit, self.rules.read_bytes())
        self.assertFalse((self.root / "manifest.json").exists())
        self.assertEqual(self.original, (self.state / "AGENTS.before").read_bytes())
        self.assertEqual(self.config.read_bytes(), b"[mcp_servers.sample]\ncommand='sample'\n")
        self.assertEqual({p: p.read_bytes() for p in self.roles}, self.roles)

    def test_corrupt_package(self):
        (self.source / "VERSION").write_text("wrong")
        with self.assertRaises(ValueError):
            optimizer.install(self.home, self.source, self.root, self.state)
        self.assertEqual(self.original, self.rules.read_bytes())

    def test_conflict_and_selective_disable(self):
        optimizer.install(self.home, self.source, self.root, self.state)
        changed = self.rules.read_bytes().replace(b"workflow:start", b"workflow:edited")
        self.rules.write_bytes(changed)
        with self.assertRaises(ValueError):
            optimizer.switch(self.home, self.state, False)
        self.assertEqual(changed, self.rules.read_bytes())
        self.assertEqual(0, optimizer.main(["--home", str(self.home), "disable", "cache"]))
        self.assertEqual({"cache": False}, json.loads((self.state / "components.json").read_bytes()))


if __name__ == "__main__":
    unittest.main()
