"""Compare two complete CSV revisions against the local row diff."""
import csv
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent / "resource-optimizer"))
from practical import compare_csv


def mass_changes(data):
    """Project a fixed set of IDs onto the two mass columns."""
    if data["added"] or data["removed"]:
        raise ValueError("The mass-only report requires the same IDs in both revisions")
    report = io.StringIO()
    writer = csv.writer(report, lineterminator="\n")
    writer.writerow(["id", "before_kg", "after_kg"])
    for key, row in data["changed"].items():
        before, after = (row[side]["mass_kg"] for side in ("before", "after"))
        if before != after:
            writer.writerow([key, before, after])
    return report.getvalue()


def run():
    import tiktoken
    tokenizer = tiktoken.get_encoding("o200k_base")
    prompt = "Перечисли изменённые позиции и массу до и после изменения, кг.\n"
    header = "id,part,mass_kg\n"
    with TemporaryDirectory() as directory:
        a, b = [Path(directory) / name for name in ("a.csv", "b.csv")]
        print("rows changed full_tokens diff_tokens reduction_pct compact_tokens compact_reduction_pct")
        for count in (10, 100, 1000):
            for path, n in ((a, 0), (b, count)):
                rows = [f"P{i:04},Балка,{2000+i+int(i<n)}\n" for i in range(1000)]
                path.write_bytes((header + "".join(rows)).encode())
            data = compare_csv(a, b, "id", ",")
            actual = {key: (int(row["before"]["mass_kg"]), int(row["after"]["mass_kg"]))
                      for key, row in data["changed"].items()}
            expected = {f"P{i:04}": (2000+i, 2001+i) for i in range(count)}
            if actual != expected or data["added"] or data["removed"]:
                raise ValueError("The local diff did not match the known changes")
            full = prompt + "A\n" + a.read_text(encoding="utf-8") + "B\n" + b.read_text(encoding="utf-8")
            diff = prompt + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            x, y = (len(tokenizer.encode(text)) for text in (full, diff))
            report = mass_changes(data)
            decoded = [(row["id"], int(row["before_kg"]), int(row["after_kg"]))
                       for row in csv.DictReader(io.StringIO(report))]
            if sorted(decoded) != sorted((k, *pair) for k, pair in expected.items()):
                raise ValueError("The compact CSV lost or duplicated a change")
            z = len(tokenizer.encode(prompt + report))
            print(1000, count, x, y, round(100*(x-y)/x, 2), z, round(100*(x-z)/x, 2))


if __name__ == "__main__":
    run()
