"""Command-level tests with ephemeral XLSX fixtures."""
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.excel_review import main


@unittest.skipUnless(find_spec("openpyxl"), "requires openpyxl")
class ExcelReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "Две ревизии"

    def run_cli(self, expected, *args):
        stream = StringIO()
        with redirect_stdout(stream), redirect_stderr(stream):
            status = main(list(map(str, args)))
        self.assertEqual(status, expected, stream.getvalue())
        return stream.getvalue()

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.folder.iterdir()}

    def test_demo_and_no_overwrite(self):
        output = self.run_cli(0, "demo", self.folder)
        for finding in ("Volumes!E2  FORMULA_CHANGED", "Volumes!E3  BROKEN_REF",
                        "Estimate!D2  FORMULA_CHANGED", "Estimate!D4  CYCLE"):
            self.assertIn(finding, output)
        before = self.snapshot()
        self.assertEqual(set(before), {f"{name}-{rev}.xlsx" for name in ("volumes", "estimate")
                                       for rev in ("base", "rev")})
        self.run_cli(2, "demo", self.folder)
        self.assertEqual(self.snapshot(), before)

    def test_read_only_with_and_without_comparison(self):
        self.run_cli(0, "demo", self.folder)
        before = self.snapshot()
        base = self.folder / "estimate-base.xlsx"
        rev = self.folder / "estimate-rev.xlsx"
        self.assertIn("NO_CACHE", self.run_cli(0, "check", base))
        single = self.run_cli(1, "check", rev)
        self.assertIn("CYCLE", single)
        self.assertNotIn("FORMULA_CHANGED", single)
        self.assertIn("Estimate!D2  FORMULA_CHANGED",
                      self.run_cli(1, "check", rev, "--baseline", base))
        self.assertEqual(self.snapshot(), before)

    def test_missing_and_incomplete(self):
        self.run_cli(0, "demo", self.folder)
        file = self.folder / "incomplete.xlsx"
        self.run_cli(2, "check", file)
        file.write_bytes(b"not a workbook")
        self.run_cli(2, "check", file)
        self.run_cli(2, "check", self.folder / "volumes-base.xlsx", "--baseline", file)
        self.assertEqual(file.read_bytes(), b"not a workbook")


if __name__ == "__main__":
    unittest.main()
