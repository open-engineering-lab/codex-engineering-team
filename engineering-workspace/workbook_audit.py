"""EW-08. Статический аудит сохранённых книг, без Excel, VBA и внешних запросов."""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation
import hashlib
import importlib.util
import json
from pathlib import Path
import posixpath
import re
import sys
from urllib.parse import unquote
import xml.etree.ElementTree as ET
import zipfile
import zlib

try:
    from openpyxl.formula import Tokenizer
    from openpyxl.formula.tokenizer import TokenizerError
    from openpyxl.formula.translate import Translator, TranslatorError
    from openpyxl.utils.cell import get_column_letter, range_boundaries
except ImportError as exc:
    raise ImportError("EW-08 требует openpyxl (проверено с 3.1.5). Установка вручную.") from exc


def _engops():
    root = Path(__file__).resolve().parent
    for folder in (root, root.parent / "engineering-workspace"):
        path = folder / "operations" / "engops.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location("ew_operations", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise ImportError("Для EW-08 требуется operations/engops.py в Engineering Workspace.")


_ops = _engops()
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
A1 = re.compile(r"\$?[A-Za-z]{1,3}\$?[0-9]{1,7}")
MAX_RANGE = 10_000
MAX_EDGES = 200_000
MAX_CELLS = 200_000
MAX_FINDINGS = 20_000
BOOK = (None, None)


def _sha(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def _check(ok, msg):
    if not ok:
        raise ValueError(msg)


def _xml(z, part):
    raw = z.read(part)
    _check(all(s not in raw for s in (b"\0", b"<!DOCTYPE", b"<!ENTITY")),
           f"Требуется XML без DTD, entities и нулевых байтов ({part})")
    return ET.fromstring(raw)


def _address(ref):
    _check(isinstance(ref, str) and A1.fullmatch(ref), f"Недопустимый адрес {ref!r}")
    col, row, _, _ = range_boundaries(ref)
    _check(1 <= row <= 1048576 and col <= 16384, f"Адрес вне листа {ref!r}")
    return f"{get_column_letter(col)}{row}"


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("Ожидается число")
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"Некорректное число {value!r}") from exc
    _check(number.is_finite(), "Ожидается конечное число")
    return number


def _cyclic_nodes(graph):
    """Два итеративных обхода. Зависимые от цикла ячейки в цикл не включаются."""
    reverse = {node: [] for node in graph}
    for node, edges in graph.items():
        for dst in edges:
            reverse[dst].append(node)
    seen, order = set(), []
    for node in graph:
        if node in seen:
            continue
        stack = [(node, False)]
        while stack:
            current, done = stack.pop()
            if done:
                order.append(current)
            elif current not in seen:
                seen.add(current)
                stack.append((current, True))
                stack.extend((dst, False) for dst in graph[current] if dst not in seen)
    while order:
        node = order.pop()
        if node not in seen:
            continue
        component, stack = [], [node]
        while stack:
            current = stack.pop()
            if current in seen:
                seen.remove(current)
                component.append(current)
                stack.extend(reverse[current])
        if len(component) > 1 or node in graph[node]:
            yield from component


class _Book:
    def __init__(self, path):
        self.path = Path(path).resolve(strict=True)
        self.digest = _sha(self.path)
        self.findings, self.sheets, self.values = [], {}, {}
        self.formulas, self.names, self.vba = {}, {}, {}
        self.constants = {}
        self.omitted = 0
        self.budget = MAX_EDGES
        self.summary = None
        self.calc = {}

    def issue(self, node, code, problem, fix, severity="error", **detail):
        if len(self.findings) >= MAX_FINDINGS:
            self.omitted += 1
            return
        sheet, cell = node
        self.findings.append(dict(sheet=sheet, cell=cell, code=code, severity=severity,
                                  problem=problem, recommended_fix=fix, **detail))

    def read(self):
        _check(self.path.suffix.lower() in {".xlsx", ".xlsm"},
               "Поддерживаются только XLSX и XLSM. XLS не анализируется.")
        with zipfile.ZipFile(self.path) as z:
            parts = z.namelist()
            _check(len(parts) <= 5000 and len(parts) == len(set(parts)), "Состав ZIP недопустим")
            _check(sum(i.file_size for i in z.infolist()) <= 96 * 1024**2 and
                   all(i.file_size <= 20 * 1024**2 and not (i.flag_bits & 1) for i in z.infolist()),
                   "Превышен лимит размера или книга зашифрована")
            _check(z.testzip() is None, "Нарушена контрольная сумма ZIP")
            for part in parts:
                if part.lower().endswith((".xml", ".rels")):
                    _xml(z, part)
                if posixpath.basename(part).lower().startswith("vbaproject") and part.lower().endswith(".bin"):
                    self.vba[part] = hashlib.sha256(z.read(part)).hexdigest()
            if self.vba and self.path.suffix.lower() == ".xlsx":
                self.issue(BOOK, "VBA_IN_XLSX", "В XLSX обнаружен проект VBA.",
                           "Проверить происхождение файла и формат без запуска макросов.")
            self.summary = _ops.xlsx_audit(self.path)
            _check(self.summary["cells"] <= MAX_CELLS, "Превышен лимит ячеек")
            workbook = _xml(z, "xl/workbook.xml")
            _check(workbook.tag == NS + "workbook", "Ожидается книга OOXML Transitional")
            calc = workbook.find(NS + "calcPr")
            if calc is not None:
                self.calc = dict(calc.attrib)
            if self.summary["external_links"]:
                self.issue(BOOK, "EXTERNAL_PART", "Обнаружены части внешних связей.",
                           "Проверить состав и ревизии источников без обновления связей.", "warning")
            rels = self._relationships(z, set(parts))
            strings = []
            if "xl/sharedStrings.xml" in parts:
                strings = [_string(si) for si in _xml(z, "xl/sharedStrings.xml").findall(NS + "si")]
            sheets = workbook.findall(f"{NS}sheets/{NS}sheet")
            _check(sheets, "В книге нет листов")
            used = set()
            for sheet in sheets:
                title = sheet.get("name")
                _check(title and title.casefold() not in self.sheets, "Имя листа отсутствует или повторяется")
                self.sheets[title.casefold()] = title
                target = rels.get(sheet.get(RID))
                if not target or target in used or target not in z.NameToInfo:
                    self.issue((title, None), "SHEET_LINK", "Нарушена связь листа и XML.",
                               "Восстановить уникальную связь с частью листа из проверенной копии.")
                    continue
                used.add(target)
                tree = _xml(z, target)
                if tree.tag != NS + "worksheet":
                    self.issue((title, None), "UNSUPPORTED_SHEET", "Объект не является расчётным листом.",
                               "Проверить тип и содержимое в Excel.", "warning")
                    continue
                self._sheet(tree, title, strings)
            for part in sorted(set(parts) - used):
                if re.fullmatch(r"xl/worksheets/[^/]+\.xml", part):
                    self.issue(BOOK, "ORPHAN_SHEET", f"Лист {part} не связан с книгой.",
                               "Проверить связи и комплектность листов.")
            for name in workbook.findall(f"{NS}definedNames/{NS}definedName"):
                label, index = name.get("name"), name.get("localSheetId")
                if not label or (index is not None and (not index.isdecimal() or int(index) >= len(sheets))):
                    self.issue(BOOK, "INVALID_NAME", "У имени отсутствует обозначение или лист.",
                               "Исправить область действия в диспетчере имён.")
                    continue
                scope = None if index is None else sheets[int(index)].get("name")
                node = (scope, "@" + label.casefold())
                if node in self.names or not (name.text or "").strip():
                    self.issue(node, "INVALID_NAME", "Пустое или повторное имя.",
                               "Проверить определение и область действия имени.")
                self.names[node] = name.text or ""
        self._dependencies()
        self._patterns()

    def _relationships(self, z, parts):
        _check({"[Content_Types].xml", "_rels/.rels", "xl/_rels/workbook.xml.rels"} <= parts,
               "Нет обязательных частей OOXML")
        rels = {}
        for filename in sorted(parts):
            if not filename.endswith(".rels"):
                continue
            base = posixpath.dirname(posixpath.dirname(filename))
            ids = set()
            for rel in _xml(z, filename):
                key, target = rel.get("Id"), rel.get("Target")
                _check(key and key not in ids and target, f"Повреждена связь {filename}")
                ids.add(key)
                if rel.get("TargetMode") == "External":
                    self.issue(BOOK, "EXTERNAL_LINK", f"Внешняя связь {filename} ({key}).",
                               "Проверить назначение ссылки без перехода по ней.", "warning")
                    continue
                part = posixpath.normpath(posixpath.join(base, unquote(target.split("#")[0]))).lstrip("/")
                if part not in parts:
                    self.issue(BOOK, "MISSING_PART", f"Не найдена часть {part} из {filename}.",
                               "Восстановить отсутствующую часть по резервной копии.")
                if filename == "xl/_rels/workbook.xml.rels":
                    rels[key] = part
        return rels

    def _sheet(self, tree, title, strings):
        for c in tree.findall(f"{NS}sheetData/{NS}row/{NS}c"):
            node = (title, _address(c.get("r")))
            _check(node not in self.values, f"Адрес {node} повторяется")
            _check(len(self.values) < MAX_CELLS, "Превышен лимит ячеек")
            t, val, f = c.get("t", "n"), c.findtext(NS + "v"), c.find(NS + "f")
            if t == "inlineStr":
                val = _string(c)
            elif t == "s":
                _check(val and val.isdecimal() and int(val) < len(strings), f"Индекс строки {node} повреждён")
                val = strings[int(val)]
            elif t == "e":
                self.issue(node, "CACHED_ERROR", f"Сохранена ошибка {val}.",
                           "Проверить формулу и входы на копии, выполнить пересчёт.")
            self.values[node] = (t, val)
            if f is not None:
                self.formulas[node] = f.text or ""
                if f.get("t", "normal") != "normal":
                    self.issue(node, "SPECIAL_FORMULA", "Общая, массивная или табличная формула.",
                               "Проверить весь диапазон в Excel.", "warning")
                if val in ("", None):
                    self.issue(node, "NO_CACHE", "Нет сохранённого результата формулы.",
                               "Пересчитать и сохранить проверочную копию.", "warning")

    def _dependencies(self):
        graph = {node: set() for node in (*self.formulas, *self.names)}
        for node, expr in list(self.formulas.items()) + list(self.names.items()):
            try:
                _check(0 < len(expr) <= 32768, "Пустая или чрезмерно длинная формула")
                tokens = [t for t in Tokenizer("=" + expr.removeprefix("=")).items if t.type != "WHITE-SPACE"]
                _syntax(tokens)
            except (TokenizerError, IndexError, ValueError) as exc:
                self.issue(node, "FORMULA_PARSE", f"Требуется проверка записи формулы ({exc}).",
                           "Сверить операторы, скобки и поддерживаемый синтаксис в Excel.", "warning")
                continue
            self.constants[node] = set()
            for i, token in enumerate(tokens):
                value = token.value
                if (i and tokens[i - 1].value == "/" and token.subtype == "NUMBER"
                        and _number(value) == 0 and (i + 1 == len(tokens) or tokens[i + 1].value != "^")):
                    self.issue(node, "ZERO_DIVISOR", "Возможное деление на явный ноль.",
                               "Проверить выбранную ветвь формулы и знаменатель.", "warning")
                if token.subtype == "NUMBER":
                    self.constants[node].add(_number(value))
                elif token.subtype == "ERROR" or (token.subtype == "RANGE" and "#REF!" in value.upper()):
                    self.issue(node, "BROKEN_REF" if "#REF!" in value.upper() else "ERROR_TOKEN",
                               f"В формуле или имени обнаружено {value}.",
                               "Сверить исходный адрес и восстановить ссылку или выражение.")
                elif token.subtype == "RANGE":
                    self._reference(graph, node, value)
                elif token.type == "FUNC" and value.upper().split(".")[-1] in {"OFFSET(", "INDIRECT("}:
                    self.issue(node, "DYNAMIC_REF", f"Зависимости через {value[:-1]} неполны.",
                               "Уточнить адреса на контрольных случаях.", "warning")
        for node in sorted(_cyclic_nodes(graph), key=str):
            self.issue(node, "CYCLE", "Возможная циклическая зависимость.",
                       "Проверить цепочку ссылок и допустимость итераций.", "warning")

    def _reference(self, graph, node, value):
        sheet, _, addr = value.rpartition("!")
        if "[" in sheet or addr.startswith("[") and "]" in addr:
            self.issue(node, "EXTERNAL_FORMULA", f"Возможная внешняя ссылка {value}.",
                       "Установить исходную книгу и её ревизию без обновления.", "warning")
            return
        if "[" in addr or ":" in sheet or re.fullmatch(r"(\$?[A-Za-z]{1,3}:\$?[A-Za-z]{1,3}|\$?\d+:\$?\d+)", addr):
            self.issue(node, "UNRESOLVED", f"Специальная ссылка {value} не раскрыта.",
                       "Проверить границы таблицы, строки, столбца или группы листов.", "warning")
            return
        title = node[0]
        if sheet:
            title = self.sheets.get(sheet.strip("'").replace("''", "'").casefold())
            if title is None:
                self.issue(node, "MISSING_SHEET", f"Не найден лист для {value}.",
                           "Восстановить имя или ссылку на существующий лист.")
                return
        for scope in (title, None):
            named = (scope, "@" + addr.casefold())
            if named in self.names:
                if self.budget <= 0:
                    self.issue(node, "RANGE_LIMIT", "Исчерпан лимит зависимостей.",
                               "Проверить зависимости отдельно.", "warning")
                    return
                self.budget -= 1
                graph[node].add(named)
                return
        if ":" not in addr and not A1.fullmatch(addr):
            self.issue(node, "UNRESOLVED_NAME", f"Не определено имя или выражение {value}.",
                       "Сверить область действия имени и синтаксис формулы.", "warning")
            return
        ends = addr.split(":")
        try:
            _check(len(ends) <= 2, "Лишнее двоеточие")
            for end in ends:
                _address(end)
            x, y, x2, y2 = range_boundaries(addr.upper())
        except ValueError:
            self.issue(node, "BAD_RANGE", f"Повреждён диапазон {value}.",
                       "Исправить обе границы в пределах A1:XFD1048576.")
            return
        if not title:
            self.issue(node, "UNRESOLVED", f"Для {value} требуется контекст листа.",
                       "Указать лист в определении имени.", "warning")
            return
        size = (abs(x2 - x) + 1) * (abs(y2 - y) + 1)
        if size > min(MAX_RANGE, self.budget):
            self.issue(node, "RANGE_LIMIT", f"Превышен лимит раскрытия {value}.",
                       "Проверить зависимости отдельно.", "warning")
            return
        self.budget -= size
        for col in range(min(x, x2), max(x, x2) + 1):
            for row in range(min(y, y2), max(y, y2) + 1):
                dst = (title, f"{get_column_letter(col)}{row}")
                if dst in graph:
                    graph[node].add(dst)

    def _patterns(self):
        for (title, addr), expr in self.formulas.items():
            x, y, _, _ = range_boundaries(addr)
            for dx, dy in [(0, 1), (1, 0)]:
                if x + 2 * dx > 16384 or y + 2 * dy > 1048576:
                    continue
                middle = (title, f"{get_column_letter(x + dx)}{y + dy}")
                end = (title, f"{get_column_letter(x + 2 * dx)}{y + 2 * dy}")
                if not expr or middle in self.formulas or end not in self.formulas:
                    continue
                try:
                    translated = Translator("=" + expr, origin=addr).translate_formula(end[1])
                except (ValueError, IndexError, TokenizerError, TranslatorError):
                    continue
                if translated == "=" + self.formulas[end]:
                    self.issue(middle, "PATTERN_GAP", "Пропуск в ряду однотипных формул.",
                               "Сверить с соседними формулами и назначением строки или столбца.", "warning")

    def apply_rules(self, rules):
        _check(isinstance(rules, list), "Правила задаются списком")
        for rule in rules:
            _check(isinstance(rule, dict) and isinstance(rule.get("sheet"), str) and
                   rule["sheet"].strip() and "cell" in rule, "Нужны sheet и cell")
            keys = set(rule) - {"sheet", "cell"}
            _check(keys and keys <= {"formula", "unit", "unit_cell", "min", "max", "allowed_constants"},
                   f"Проверьте состав правила {rule}")
            title = self.sheets.get(rule["sheet"].casefold(), rule["sheet"])
            node = (title, _address(rule["cell"]))
            bounds = {k: _number(rule[k]) for k in ("min", "max") if k in rule}
            _check(len(bounds) < 2 or bounds["min"] <= bounds["max"], "min превышает max")
            _check(rule.get("formula", True) is True, "Допустимо только formula=true")
            if "formula" in rule or "allowed_constants" in rule:
                if node not in self.formulas:
                    self.issue(node, "MISSING_FORMULA", "Нет обязательной формулы.",
                               "Восстановить выражение по утверждённой методике.")
            if "allowed_constants" in rule:
                _check(isinstance(rule["allowed_constants"], list), "Нужен список разрешённых чисел")
                allowed = {abs(_number(x)) for x in rule["allowed_constants"]}
                suspect = sorted(self.constants.get(node, set()) - allowed)
                if suspect:
                    self.issue(node, "UNAPPROVED_CONSTANT", f"Константы вне перечня {list(map(str, suspect))}.",
                               "Указать источник коэффициента или заменить ссылкой на исходные данные.", "warning")
            if "unit" in rule or "unit_cell" in rule:
                expected = rule.get("unit")
                _check(isinstance(expected, str) and expected.strip(), "Нужна единица unit")
                u = (title, _address(rule.get("unit_cell")))
                actual = self.values.get(u, (None, None))[1]
                if actual != expected:
                    self.issue(u, "UNIT_MISMATCH", f"Для {node[1]} задано {expected!r}, в книге {actual!r}.",
                               "Сверить размерность и перевод величины вместе с обозначением единицы.")
            if bounds:
                kind, raw = self.values.get(node, (None, None))
                try:
                    _check(kind == "n", "Ожидается числовая ячейка")
                    number = _number(raw)
                except ValueError:
                    self.issue(node, "BOUND_UNKNOWN", "Нет числового значения для проверки границы.",
                               "Сверить тип входа или получить результат пересчёта копии.", "warning")
                    continue
                if number < bounds.get("min", number) or number > bounds.get("max", number):
                    self.issue(node, "BOUND_VIOLATION", f"Сохранённое число {raw} вне заданных границ.",
                               "Проверить допустимый диапазон, стадию и единицы.",
                               limits={k: str(v) for k, v in bounds.items()}, cached=node in self.formulas)

    def compare(self, previous):
        for node in sorted(self.formulas.keys() | previous.formulas.keys()):
            before, after = previous.formulas.get(node), self.formulas.get(node)
            if before != after:
                self.issue(node, "FORMULA_CHANGED", "Изменился состав или текст формул.",
                           "Сверить изменение с журналом ревизии.", "warning", before=before, after=after)
        if previous.vba != self.vba:
            self.issue(BOOK, "VBA_CHANGED", "Изменился проект VBA или его подпись.",
                       "Проверить источник файла и разрешённость изменения без запуска макросов.")

    def report(self):
        after = _sha(self.path)
        _check(after == self.digest, f"Файл изменился во время проверки {self.path}. Отчёт недействителен.")
        return dict(path=str(self.path), sha256_before=self.digest, sha256_after=after, unchanged=True,
                    sheets=list(self.sheets.values()), calculation_properties=self.calc,
                    vba_sha256=self.vba, static_summary=self.summary, findings=self.findings,
                    severity_counts=dict(Counter(x["severity"] for x in self.findings)),
                    omitted_findings=self.omitted)


def _syntax(tokens):
    _check(tokens and tokens[-1].type not in {"OPERATOR-INFIX", "OPERATOR-PREFIX", "SEP"},
           "Незаконченное выражение")
    stack = []
    for i, token in enumerate(tokens):
        if token.subtype == "CLOSE" or token.type == "SEP":
            _check(i and tokens[i - 1].type not in {"OPERATOR-INFIX", "OPERATOR-PREFIX"},
                   "Отсутствует операнд")
        if token.subtype == "OPEN":
            stack.append(token.type)
        elif token.subtype == "CLOSE":
            _check(stack and stack.pop() == token.type, "Непарные скобки")
    _check(not stack, "Незакрытая скобка")


def _string(element):
    return "".join(t.text or "" for t in element.iter(NS + "t"))


def _read(path):
    book = _Book(path)
    try:
        book.read()
    except (ValueError, KeyError, IndexError, ET.ParseError, zipfile.BadZipFile, RuntimeError,
            LookupError, OverflowError, zlib.error, EOFError) as exc:
        book.issue(BOOK, "INCOMPLETE", f"Проверка структуры не завершена ({exc}).",
                   "Проверить формат, лимиты, связи и целостность файла на копии.")
        book.incomplete = True
    else:
        book.incomplete = any(item["code"] in {"MISSING_PART", "SHEET_LINK", "ORPHAN_SHEET"}
                              for item in book.findings)
    return book


def audit_workbook(path, *, baseline=None, rules=None):
    """Возвращает JSON-совместимый отчёт. Никаких изменений книги или расчёта формул."""
    current = _read(path)
    previous = _read(baseline) if baseline is not None else None
    if not current.incomplete:
        if rules is not None:
            current.apply_rules(rules)
        if previous is not None and not previous.incomplete:
            current.compare(previous)
    incomplete = current.incomplete or bool(previous and previous.incomplete)
    return dict(mode="static", recalculated=False, rules_applied=len(rules or []) if not current.incomplete else 0,
                incomplete=incomplete, compared=previous is not None and not incomplete,
                baseline=previous.report() if previous else None, **current.report())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--baseline")
    parser.add_argument("--rules", type=Path)
    args = parser.parse_args(argv)
    try:
        rules = json.loads(args.rules.read_text(encoding="utf-8-sig")) if args.rules else []
        _check(isinstance(rules, list), "Ожидается список правил")
        result = audit_workbook(args.file, baseline=args.baseline, rules=rules)
    except (OSError, ValueError) as exc:
        print(json.dumps({"mode": "static", "recalculated": False, "error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["incomplete"]:
        return 2
    return int(bool(result["findings"] or (result["baseline"] or {}).get("findings")))


if __name__ == "__main__":
    sys.exit(main())
