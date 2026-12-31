"""Small read-only operations using installed local libraries."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path
import re
import sys

UNITS = {
    "mm": ("length", "0.001"), "cm": ("length", "0.01"), "m": ("length", "1"),
    "N": ("force", "1"), "kN": ("force", "1000"), "MN": ("force", "1000000"),
    "Pa": ("stress", "1"), "kPa": ("stress", "1000"), "MPa": ("stress", "1000000"),
    "GPa": ("stress", "1000000000"),
}

def convert(value, source, target):
    src, a = UNITS[source]
    dst, b = UNITS[target]
    if src != dst:
        raise ValueError("Несовместимые размерности")
    value = Decimal(value)
    if not value.is_finite():
        raise ValueError("Требуется конечное число")
    return str(value * Decimal(a) / Decimal(b))

def sheet(path, name, cells):
    from openpyxl import load_workbook
    from openpyxl.utils.cell import range_boundaries
    bounds = range_boundaries(cells)
    if any(n is None for n in bounds):
        raise ValueError("Укажите ограниченный диапазон ячеек.")
    a,b,c,d = bounds
    if not (a <= c <= 16384 and b <= d <= 1048576 and (c-a+1)*(d-b+1) <= 10000):
        raise ValueError("Недопустимый диапазон или более 10 000 ячеек")
    book = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    try:
        return list(book[name].iter_rows(min_row=b,max_row=d,min_col=a,max_col=c,values_only=True))
    finally:
        book.close()

def compare_csv(path_a, path_b, key, delimiter):
    def load(path):
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, delimiter=delimiter)
            fields = reader.fieldnames or []
            if key not in fields or len(set(fields)) != len(fields):
                raise ValueError("Нет ключевого столбца или заголовок неоднозначен")
            data = {}
            for row in reader:
                name = row[key]
                if not name or name in data or None in row or None in row.values():
                    raise ValueError("Пустой/повторный ключ или неверная длина строки")
                data[name] = row
            return fields, data
    columns_a, a = load(path_a)
    columns_b, b = load(path_b)
    return {"columns_before": columns_a, "columns_after": columns_b,
            "added": sorted(b.keys()-a.keys()), "removed": sorted(a.keys()-b.keys()),
            "changed": {k: {"before": a[k], "after": b[k]} for k in sorted(a.keys() & b.keys()) if a[k] != b[k]}}

def pdf_pages(path, first, last):
    from pypdf import PdfReader
    with path.open("rb") as stream:
        r = PdfReader(stream)
        if not (1 <= first <= last <= len(r.pages)):
            raise ValueError("Страницы вне диапазона")
        return {k: r.pages[k-1].extract_text() for k in range(first,last+1)}

def paragraphs(path, first, last):
    from docx import Document
    doc = Document(path)
    if not 1 <= first <= last <= len(doc.paragraphs):
        raise ValueError("Абзацы вне диапазона")
    return {i: doc.paragraphs[i-1].text for i in range(first,last+1)}

def main(argv):
    p = argparse.ArgumentParser(prog="optimizer local")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sheet")
    s.add_argument("file",type=Path)
    s.add_argument("sheet")
    s.add_argument("cells")
    for command in ("pdf-pages","docx-paragraphs"):
        s = sub.add_parser(command)
        s.add_argument("file",type=Path)
        s.add_argument("first",type=int)
        s.add_argument("last",type=int)
    s = sub.add_parser("compare-csv")
    s.add_argument("before",type=Path)
    s.add_argument("after",type=Path)
    s.add_argument("key")
    s.add_argument("--delimiter",default=",")
    s = sub.add_parser("convert")
    s.add_argument("value")
    s.add_argument("source",choices=UNITS)
    s.add_argument("target",choices=UNITS)
    args = p.parse_args(argv)
    try:
        if args.command == "sheet":
            result = sheet(args.file,args.sheet,args.cells)
        elif args.command == "compare-csv":
            result = compare_csv(args.before,args.after,args.key,args.delimiter)
        elif args.command == "pdf-pages":
            result = pdf_pages(args.file,args.first,args.last)
        elif args.command == "docx-paragraphs":
            result = paragraphs(args.file,args.first,args.last)
        else:
            result = convert(args.value,args.source,args.target)
        print(json.dumps(result,ensure_ascii=False,indent=2,default=str))
        return 0
    except (OSError, ValueError, ImportError, KeyError) as error:
        print(str(error), file=sys.stderr)
        return 1
