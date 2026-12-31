import argparse
import concurrent.futures
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

import local_ops as ops


class LocalOpsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source.txt"
        self.source.write_text("test", encoding="utf-8")
        self.cache = self.root / "state"
        self.args = argparse.Namespace(file=self.source, operation="text", encoding="utf-8",
                                       dep=[], no_cache=False, saved_snapshot=True,
                                       revision="1", standard="1")

    def get(self):
        return ops.derive_command(self.cache, self.args)["cache"]

    def test_hash_revision_standard_and_dependencies(self):
        self.assertEqual(self.get(), "miss")
        self.assertEqual(self.get(), "hit")
        self.source.write_text("changed", encoding="utf-8")
        self.assertEqual(self.get(), "miss")
        self.args.revision = "2"
        self.assertEqual(self.get(), "miss")
        self.args.standard = "2"
        self.assertEqual(self.get(), "miss")
        dep = self.root / "dep"
        dep.write_text("1")
        self.args.dep = [dep]
        self.assertEqual(self.get(), "miss")
        self.assertEqual(self.get(), "hit")
        dep.write_text("2")
        self.assertEqual(self.get(), "miss")

    def test_bypass(self):
        self.args.saved_snapshot = False
        self.assertEqual(self.get(), "bypass")
        self.args.saved_snapshot = True
        self.assertEqual(ops.derive_command(self.cache, self.args, False)["cache"], "bypass")
        self.assertFalse(self.cache.exists())

    def test_parallel_safety_and_corruption(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            outcomes = list(executor.map(lambda _: self.get(), range(16)))
        self.assertIn("hit", outcomes)
        self.assertEqual(ops.cache_admin(self.cache, "cache-status")["integrity"], ["ok"])
        conn = ops.connect(self.cache)
        try:
            with conn:
                conn.execute("UPDATE cache SET payload=?", (b"tampered",))
        finally:
            conn.close()
        self.assertEqual(ops.cache_admin(self.cache, "cache-status")["bad_payloads"], 1)
        self.assertEqual(self.get(), "miss")
        self.assertEqual(ops.cache_admin(self.cache, "cache-clear")["entries"], 0)

    def test_ttl_and_limits(self):
        conn = ops.connect(self.cache)
        try:
            with conn:
                conn.execute("INSERT INTO cache VALUES (?,?,?,?,?)", ("expired", b"v", "x", 1, 2))
                conn.execute("INSERT INTO cache VALUES (?,?,?,?,?)",
                             ("large", b"a" * ops.CACHE_BYTES, "x", 1, 1000))
                ops.prune(conn, 3)
                self.assertEqual(conn.execute("SELECT count(*) FROM cache").fetchone()[0], 0)
        finally:
            conn.close()

    def test_checkpoint_invalidated(self):
        state = self.root / "state.json"
        state.write_text(json.dumps({"goal": "sample", "revision": "1"}), encoding="utf-8")
        checkpoint = self.root / "checkpoint.json"
        args = argparse.Namespace(state=state, checkpoint=checkpoint, file=[self.source])
        ops.checkpoint_save(args)
        self.assertTrue(ops.checkpoint_check(checkpoint)["current"])
        self.source.unlink()
        self.assertFalse(ops.checkpoint_check(checkpoint)["current"])

    def test_xlsx_formulas(self):
        source = self.root / "sample.xlsx"
        ns = ops.XLSX_NS["m"]
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("xl/workbook.xml", f'<workbook xmlns="{ns}"><sheets>'
                            '<sheet name="sample"/></sheets></workbook>')
            archive.writestr("xl/worksheets/my-sheet.xml", f'<worksheet xmlns="{ns}">'
                            '<sheetData><row><c r="A1"><f>2+2</f></c></row></sheetData></worksheet>')
        result = ops.derive("formulas", source.read_bytes(), "utf-8")
        self.assertEqual(result["sheets"][0]["name"], "sample")
        self.assertEqual(result["formulas_by_xml_member"]["xl/worksheets/my-sheet.xml"][0]["formula"], "2+2")


if __name__ == "__main__":
    unittest.main()
