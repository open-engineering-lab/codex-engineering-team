"""Read-only workbook review and two synthetic revision exercises."""
import argparse
from collections import Counter
from pathlib import Path
import sys


EXPECTED = {
    "volumes": [
        ("Volumes", "E2", "FORMULA_CHANGED"),
        ("Volumes", "E3", "FORMULA_CHANGED"),
        ("Volumes", "E3", "BROKEN_REF"),
    ],
    "estimate": [
        ("Estimate", "D2", "FORMULA_CHANGED"),
        ("Estimate", "D4", "FORMULA_CHANGED"),
        ("Estimate", "D4", "CYCLE"),
    ],
}


def write_pair(folder, name):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    sheet = book.active
    sheet.title = name.title()
    if name == "volumes":
        sheet.append(["Slab", "Length (m)", "Width (m)", "Depth (m)", "Volume (m³)"])
        sheet.append(["A", 10, 3, 0.2, "=B2*C2*D2"])
        sheet.append(["B", 8, 2, 0.25, "=B3*C3*D3"])
        sheet.append(["Total", None, None, None, "=SUM(E2:E3)"])
        changes = {"E2": 5, "E3": "=B3*C3*#REF!"}
    else:
        sheet.append(["Slab", "Volume (m³)", "Rate (RUB/m³)", "Amount (RUB)"])
        sheet.append(["A", 6, 5000, "=B2*C2"])
        sheet.append(["B", 4, 6000, "=B3*C3"])
        sheet.append(["Total", None, None, "=SUM(D2:D3)"])
        changes = {"D2": "=B2*C3", "D4": "=SUM(D2:D4)"}
    sheet.freeze_panes = "B2"
    for cell in sheet[1]:
        sheet.column_dimensions[get_column_letter(cell.column)].width = 19
        cell.fill = PatternFill("solid", fgColor="18475F")
        cell.font = Font(bold=True, color="FFFFFF")
    for cell in sheet[4]:
        cell.font = Font(bold=True)
    for row in sheet.iter_rows(min_row=2, min_col=2):
        for cell in row:
            cell.number_format = "#,##0.00"
    for suffix in ("base", "rev"):
        if suffix == "rev":
            for address, value in changes.items():
                sheet[address] = value
        with (folder / f"{name}-{suffix}.xlsx").open("xb") as output:
            book.save(output)
    book.close()


def summarize(book):
    issues = Counter()
    cache = 0
    for position, item in enumerate(book["findings"], 1):
        sheet, cell, code = item["sheet"], item["cell"], item["code"]
        if code == "NO_CACHE":
            cache += 1
            continue
        issues[sheet, cell, code] += 1
        if position - cache <= 20:
            location = "!".join(part for part in (sheet, cell) if part) or "workbook"
            print(f"  {location}  {code}")
    print(f"  Findings: {issues.total()} | No saved result (NO_CACHE): {cache}")
    if issues.total() > 20 or book["omitted_findings"]:
        print("  Output truncated. See engineering-workspace/workbook_audit.py for details.")
    return issues


def review(audit, path, baseline=None, expected=None):
    result = audit(path, baseline=baseline)
    prior = result["baseline"]
    if prior:
        print(f"Baseline: {baseline.name}")
        prior_issues = summarize(prior)
    else:
        prior_issues = Counter()
    print(f"Review: {path.name}")
    issues = summarize(result)
    if result["incomplete"] or result["omitted_findings"] or (prior and prior["omitted_findings"]):
        print("Incomplete review.", file=sys.stderr)
        return 2
    if expected is not None:
        if not result["compared"] or prior_issues or issues != Counter(expected):
            print("Unexpected demo results.", file=sys.stderr)
            return 1
        return 0
    return int(bool(issues or prior_issues))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    demo = commands.add_parser("demo", help="Generate four XLSX files in a new folder")
    demo.add_argument("folder", type=Path)
    check = commands.add_parser("check", help="Review a saved XLSX or XLSM file")
    check.add_argument("file", type=Path)
    check.add_argument("--baseline", type=Path)
    args = parser.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engineering-workspace"))
    try:
        from workbook_audit import audit_workbook
    except ImportError as exc:
        print(f"Check installation and install openpyxl>=3.1 ({exc})", file=sys.stderr)
        return 2
    finally:
        sys.path.pop(0)
    print("Static review only. No recalculation. NO_CACHE is informational here.")
    try:
        if hasattr(args, "file"):
            return review(audit_workbook, args.file, args.baseline)
        args.folder.mkdir()
        for name, expected in EXPECTED.items():
            write_pair(args.folder, name)
            status = review(audit_workbook, args.folder / f"{name}-rev.xlsx",
                            args.folder / f"{name}-base.xlsx", expected)
            if status:
                return status
    except (OSError, ValueError) as exc:
        print(f"Review failed: {exc}", file=sys.stderr)
        return 2
    print("PASS: 6 expected findings across 4 cells.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
