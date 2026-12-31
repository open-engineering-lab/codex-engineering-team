import csv
import io
import unittest

from benchmark import mass_changes


class MassChanges(unittest.TestCase):
    def setUp(self):
        self.data = {"added": [], "removed": [], "changed": {}}

    def rows(self):
        return list(csv.reader(io.StringIO(mass_changes(self.data))))

    def test_header_only(self):
        self.assertEqual(self.rows(), [["id", "before_kg", "after_kg"]])

    def test_round_trip(self):
        key = 'A, "02"'
        self.data["changed"][key] = {"before": {"mass_kg": "0"}, "after": {"mass_kg": "10.50"}}
        self.assertEqual(self.rows()[1:], [[key, "0", "10.50"]])

    def test_ignore_other_fields(self):
        self.data["changed"]["B"] = {"before": {"mass_kg": "2", "part": "x"},
                                     "after": {"mass_kg": "2", "part": "y"}}
        self.assertEqual(len(self.rows()), 1)

    def test_reject_different_ids(self):
        for field in ("added", "removed"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                mass_changes({**self.data, field: ["C"]})
