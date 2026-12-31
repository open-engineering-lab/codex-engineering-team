"""Select the shortest complete prompt for comparing two CSV revisions."""
import argparse
import csv
import io
import json
from pathlib import Path
import re
import sys

from benchmark import compare_csv, mass_changes


class Revision:
    """Read once so validation, the local diff and the prompt see the same CSV."""

    def __init__(self, path):
        self.text = path.read_bytes().decode("utf-8-sig")
        if not self.text.endswith(("\n", "\r")):
            self.text += "\n"
        reader = csv.reader(self.open(), strict=True)
        fields = next(reader, [])
        if (not {"id", "mass_kg"}.issubset(fields) or len(fields) != len(set(fields))
                or any(not field.strip() for field in fields)):
            raise ValueError(f"{path}: нужны уникальные заголовки, включая id и mass_kg")
        self.rows = {}
        for values in reader:
            if len(values) != len(fields):
                raise ValueError(f"{path}:{reader.line_num}: неверное число полей")
            row = dict(zip(fields, values))
            key = row["id"]
            if not key.strip() or key in self.rows:
                raise ValueError(f"{path}:{reader.line_num}: пустой или повторный id")
            if not re.fullmatch(r"[+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?",
                                row["mass_kg"].strip()):
                raise ValueError(f"{path}:{reader.line_num}: неверная масса, кг")
            self.rows[key] = row

    def open(self, *, encoding="utf-8-sig", newline=""):
        """Provide compare_csv with a fresh stream of already decoded text."""
        return io.StringIO(self.text, newline=newline)


def candidates(path_a, path_b, mass_only=False):
    a, b = Revision(path_a), Revision(path_b)
    data = compare_csv(a, b, "id", ",")
    # compare_csv returns only IDs for rows present in one revision.
    for name, revision in (("added", b), ("removed", a)):
        data[name] = [revision.rows[key] for key in data[name]]
    prompt = ("Перечисли изменения массы по id до и после в кг, включая добавления и удаления.\n"
              if mass_only else
              "Сравни по id. Укажи изменения столбцов, добавленные и удалённые строки "
              "и все изменения полей до и после. Масса в кг.\n")
    choices = {
        "full": prompt + "A\n" + a.text + "B\n" + b.text,
        "diff": prompt + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
    }
    if mass_only and not data["added"] and not data["removed"]:
        # The benchmark writer uses LF and does not quote a lone CR.
        if not any("\r" in value for revision in (a, b) for row in revision.rows.values()
                   for value in (row["id"], row["mass_kg"])):
            choices["compact"] = prompt + mass_changes(data)
    return choices


def select(choices):
    import tiktoken

    tokenizer = tiktoken.get_encoding("o200k_base")
    counts = {name: len(tokenizer.encode_ordinary(text)) for name, text in choices.items()}
    return min(counts, key=counts.get), counts


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--mass-only", action="store_true", help="compare only mass changes by id")
    args = parser.parse_args()
    try:
        choices = candidates(args.a, args.b, args.mass_only)
        selected, counts = select(choices)
    except (OSError, ValueError, csv.Error, ImportError) as exc:
        parser.error(str(exc))
    print(json.dumps({"selected": selected, "tokens": counts}), file=sys.stderr)
    sys.stdout.buffer.write(choices[selected].encode("utf-8"))


if __name__ == "__main__":
    main()
