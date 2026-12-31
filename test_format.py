import csv
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from select_format import candidates, select


class FormatTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.a, self.b = (Path(directory.name) / name for name in ("a.csv", "b.csv"))
        self.header = "id,mass_kg,part\n"
        self.a.write_bytes((self.header + "A,0,x\n").encode("utf-8-sig"))

    def test_added_removed(self):
        self.b.write_bytes((self.header + 'B,10.50,"a,b"').encode())
        for mode in (False, True):
            choices = candidates(self.a, self.b, mode)
            self.assertNotIn("compact", choices)
            diff = json.loads(choices["diff"].split("\n", 1)[1])
            self.assertEqual(diff["added"], [{"id": "B", "mass_kg": "10.50", "part": "a,b"}])
            self.assertEqual(diff["removed"], [{"id": "A", "mass_kg": "0", "part": "x"}])

    def test_other_fields(self):
        self.b.write_bytes((self.header + "A,0,y").encode())
        complete = candidates(self.a, self.b)
        self.assertNotIn("compact", complete)
        self.assertEqual(json.loads(complete["diff"].split("\n", 1)[1])
                         ["changed"]["A"]["after"]["part"], "y")
        compact = candidates(self.a, self.b, True)["compact"]
        self.assertEqual(compact.splitlines()[1:], ["id,before_kg,after_kg"])

    def test_invalid(self):
        for value in ("", "id,part\n", "id,mass_kg,id\n", "id,mass_kg,\n",
                      *(self.header + row for row in ("A,1", " ,1,x", "A,1,x\nA,2,y",
                                                      "A,,x", "A,NaN,x", "A,-1,x", 'A,2,"x'))):
            with self.subTest(value=value), self.assertRaises((ValueError, csv.Error)):
                self.b.write_bytes(value.encode())
                candidates(self.a, self.b)

    @unittest.skipUnless(importlib.util.find_spec("tiktoken"), "optional tiktoken")
    def test_tokens_and_cli(self):
        import tiktoken
        encoder = tiktoken.get_encoding("o200k_base")
        for count, mode, expected in ((1, False, "diff"), (100, False, "full"),
                                      (100, True, "compact")):
            for path, n in ((self.a, 0), (self.b, count)):
                rows = [f"P{i},{i + int(i < n)},Балка\n" for i in range(100)]
                path.write_bytes((self.header + "".join(rows)).encode())
            choices = candidates(self.a, self.b, mode)
            selected, counts = select(choices)
            self.assertEqual(selected, expected)
            self.assertEqual(counts, {k: len(encoder.encode(v)) for k, v in choices.items()})
            cmd = [sys.executable, "-B", Path(__file__).with_name("select_format.py"), self.a, self.b]
            result = subprocess.run(cmd + (["--mass-only"] if mode else []),
                                    check=True, capture_output=True)
            self.assertEqual(result.stdout.decode(), choices[selected])
            self.assertEqual(json.loads(result.stderr), {"selected": selected, "tokens": counts})
