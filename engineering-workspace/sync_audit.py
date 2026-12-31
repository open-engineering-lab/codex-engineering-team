"""EW-10. Сверка выбранных параметров сохранённых ревизий без записи."""
import argparse
import csv
from decimal import Inexact, localcontext
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import re
import sys

from dependencies import Graph
from engineering_calculations import calculate
import memory
from model_types import CATEGORIES, validate_parameter


_path = memory.HOME_DIR / "engineering-workspace/operations/engops.py"
_spec = importlib.util.spec_from_file_location("installed_engops", _path)
ops = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ops)
require, nonempty = ops.require, ops.nonempty
SIDES = ("expected", "actual")
ERRORS = (ValueError, OSError, KeyError, TypeError, ArithmeticError, csv.Error, StopIteration)
ALIASES = {"m^2": "m2", "mm^2": "mm2", "cm^2": "cm2"}
SI_ONLY = {"m^3", "m^4", "N*m", "N/m", "Pa"}


def _stage(source, stage=None):
    declared = source.get("stage")
    if stage is None:
        stage = declared
    require(nonempty(stage), "Не задана стадия")
    require(declared is None or declared == stage, "Стадия источника противоречит записи")
    return stage


def _snapshot(root, source, cache):
    rows = ops.source_data(root, source, cache)
    path = ops.safe_path(root, source["snapshot"])
    with path.open(encoding="utf-8-sig", newline="") as f:
        fields = next(csv.reader(f))
    if "stage" in fields:
        stages = ops.csv_rows(path, ("key", "stage"))
        rows = {key: dict(row, stage=_stage(source, stages[key]["stage"])) for key, row in rows.items()}
    else:
        rows = {key: dict(row, stage=_stage(source)) for key, row in rows.items()}
    require(ops.sha(path) == source["snapshot_sha256"].lower(), "Снимок изменён во время чтения")
    return rows


def _xlsx(raw, source):
    from openpyxl import load_workbook
    from openpyxl.utils import quote_sheetname, column_index_from_string

    cells = source.get("cells")
    require(isinstance(cells, dict) and cells, "Укажите ячейки XLSX")
    rows = {}
    book = load_workbook(BytesIO(raw), read_only=True, data_only=False, keep_links=False)
    try:
        for key, cell in cells.items():
            require(nonempty(key) and isinstance(cell, dict), "Ошибочная ссылка XLSX")
            sheet, addr = cell["sheet"], cell["cell"]
            match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", addr)
            require(match and column_index_from_string(match[1]) <= 16384
                    and int(match[2]) <= 1048576, "Ожидается адрес одной ячейки A1")
            item = book[sheet][addr]
            require(item.data_type in ("n", "s", "inlineStr") and type(item.value) in (int, float, str),
                    f"{sheet}!{addr}: нужна константа, формулы и пустые ячейки недопустимы")
            rows[key] = dict(value=str(item.value).strip(), unit=cell["unit"],
                             locator=f"{quote_sheetname(sheet)}!{addr}", stage=_stage(source, cell.get("stage")))
    finally:
        book.close()
    return rows


def _model(root, raw, source):
    data, rev = memory.base_state(raw)
    require(str(rev) == source["revision"], "Ревизия модели не совпадает с memory_revision")
    graph = Graph(root, data)
    stale = graph.states()
    rows = {}
    for key in source["parameters"]:
        ref = f"parameters/{key}"
        require(nonempty(key) and ref in graph.nodes and key not in rows, f"Нет параметра или повтор {ref}")
        p = graph.nodes[ref]
        validate_parameter(p, graph.document_rows)
        model = p["ew_model"]
        require(not stale.get(ref) and p["status"] != "conflict", f"Нужна повторная проверка {ref}")
        require(type(p["value"]) in (int, float, str), f"Нужно скалярное значение {ref}")
        if "source_doc" in p:
            doc = "documents/" + p["source_doc"]
            require(not graph.document_problem(doc) and not stale.get(doc), f"Проверьте документ {doc}")
        rows[key] = dict(value=str(p["value"]).strip(), unit=p["unit"], locator=ref,
                         stage=_stage(source, model["stage"]), origin=model["origin"],
                         category=model["category"], status=p["status"],
                         source_doc=p.get("source_doc"), source_locator=p.get("locator"))
    return rows


def _read(root, source, cache):
    require(isinstance(source, dict) and nonempty(source.get("revision"))
            and nonempty(source.get("sha256")), "Нужны ревизия и SHA-256")
    doc = ops.safe_path(root, source["document"])
    mode = source.get("mode", "snapshot")
    if mode == "snapshot":
        rows = _snapshot(root, source, cache)
    else:
        raw = doc.read_bytes()
        require(memory.digest(raw) == source["sha256"].lower(), "Изменён исходный файл")
        if mode == "xlsx":
            require(doc.suffix.lower() == ".xlsx", "Нужен файл XLSX")
            try:
                rows = _xlsx(raw, source)
            except Exception as exc:
                raise ValueError(f"Ошибка XLSX: {exc}") from exc
        elif mode == "model":
            require(doc == memory.registry(root)[1], "Ожидается реестр проекта")
            require(isinstance(source.get("parameters"), list), "Нужен список ID параметров")
            rows = _model(root, raw, source)
        elif mode == "calculation":
            task = memory.decode(raw)
            require(isinstance(task, dict) and isinstance(task.get("inputs"), dict), "Нужны входы EW-07")
            require(nonempty(task.get("stage")), "Укажите стадию в задании EW-07")
            stage = _stage(source, task["stage"])
            values = calculate(task["method"], **task["inputs"])
            rows = {key: dict(value=str(v), unit=u, locator=f"EW-07/{task['method']}/{key}", stage=stage)
                    for key, (v, u) in values.items()}
        else:
            raise ValueError("Неизвестный способ чтения")
    require(ops.sha(doc) == source["sha256"].lower(), "Документ изменён во время чтения")
    require(rows, "Нет данных для сверки")
    return rows


def _number(row, unit):
    src = ALIASES.get(row["unit"], row["unit"])
    dst = ALIASES.get(unit, unit)
    if src == dst and src in SI_ONLY:
        return ops.decimal(row["value"])
    return ops.convert(row["value"], src, dst)


def _evaluate(rule, result):
    a, b = (result[side] for side in SIDES)
    category = rule.get("category")
    require(category in (*CATEGORIES, "count", "mass"), "Неизвестная категория")
    require((a["source"], a["key"]) != (b["source"], b["key"])
            and (a["sha256"].lower(), a["locator"]) != (b["sha256"].lower(), b["locator"]),
            "Повтор той же записи")
    for row in (a, b):
        require(nonempty(row["value"]) and nonempty(row["locator"]), "Нет значения или адреса")
        if "category" in row:
            allowed = {category}
            if category in ("count", "mass"):
                allowed.update(("result", "section", "connection", "geometry"))
            require(row["category"] in allowed, "Категория модели не соответствует правилу")
    if a["stage"] != b["stage"]:
        result.update(status="DIFFERENT_STAGE", reason="Разные стадии, численное сравнение исключено")
        return
    require(rule.get("stage", a["stage"]) == a["stage"], "Стадия не соответствует заданию")
    approved = rule.get("approved_source")
    if approved is not None:
        candidates = [row for row in (a, b) if row["source"] == approved]
        require(len(candidates) == 1 and nonempty(rule.get("approval_basis")),
                "Укажите один источник пары и основание утверждения")
        require(candidates[0].get("origin", "approved") == "approved", "Параметр модели не утверждён")
    if rule["kind"] == "number":
        unit = rule["unit"]
        require(nonempty(unit), "Нет единицы правила")
        with localcontext() as ctx:
            ctx.prec = 64
            ctx.traps[Inexact] = True
            tol = ops.decimal(rule["abs_tol"])
            require(tol >= 0, "Отрицательный допуск")
            av, bv = _number(a, unit), _number(b, unit)
            if category == "count":
                require(unit in ("шт", "pcs") and all(v >= 0 and v == v.to_integral_value() for v in (av, bv)),
                        "Количество задают целым неотрицательным числом штук")
            if category == "mass":
                require(ops.UNITS[unit][0] == "mass" and min(av, bv) >= 0, "Нужна неотрицательная масса")
            delta = bv - av
            match = abs(delta) <= tol
            result.update(delta=str(delta), unit=unit, abs_tol=str(tol))
    elif rule["kind"] == "text":
        require(category not in ("count", "mass"), "Необходима числовая проверка")
        require(all(row["unit"] == "" or (row.get("mode") == "model" and row["unit"] == "1")
                    for row in (a, b)), "Текст не должен иметь единиц")
        match = a["value"] == b["value"]
    else:
        raise ValueError("Неизвестный вид проверки")
    result["status"] = "MATCH" if match else "MISMATCH"
    if approved is not None:
        result.update(approved_source=approved, approval_basis=rule["approval_basis"])
    if not match:
        result["action"] = "CHECK_AGAINST_APPROVAL" if approved else "REVIEW_BOTH"


def compare(root, spec):
    """Проверить явные пары. Порядок expected/actual задаёт только знак разности."""
    root = Path(root).resolve(strict=True)
    require(isinstance(spec, dict) and type(spec.get("schema_version")) is int
            and spec["schema_version"] == 1, "Ожидается schema_version 1")
    sources, checks = spec.get("sources"), spec.get("checks")
    require(isinstance(sources, dict) and sources and all(map(nonempty, sources)), "Нет источников")
    require(isinstance(checks, list) and checks, "Нет правил")
    data, cache, blocked = {}, {}, {}
    for sid, src in sources.items():
        try:
            data[sid] = _read(root, src, cache)
        except ERRORS as exc:
            blocked[sid] = str(exc)
    seen, used, results = set(), set(), []
    for rule in checks:
        require(isinstance(rule, dict) and nonempty(rule.get("id")) and rule["id"] not in seen,
                "Нет ID или повторное правило")
        seen.add(rule["id"])
        result = dict(id=rule["id"], category=rule.get("category"), kind=rule.get("kind"),
                      approved_source=None)
        issues = []
        for side in SIDES:
            ref = rule.get(side)
            row = result[side] = {}
            try:
                require(isinstance(ref, dict) and nonempty(ref.get("source")) and nonempty(ref.get("key")),
                        "Нужны source и key")
                sid, key = ref["source"], ref["key"]
                used.add((sid, key))
                require(sid in sources, f"Нет источника {sid}")
                src = sources[sid]
                require(isinstance(src, dict), "Неверное описание источника")
                row.update(source=sid, key=key, mode=src.get("mode", "snapshot"))
                row.update({k: src[k] for k in ("document", "revision", "sha256", "snapshot",
                                                "snapshot_sha256") if k in src})
                require(sid not in blocked, blocked.get(sid))
                require(key in data[sid], f"Нет ключа {sid}/{key}")
                row.update(data[sid][key])
            except ERRORS as exc:
                row["ref"] = ref
                issues.append(f"{side}: {exc}")
        try:
            require(not issues, " | ".join(issues))
            _evaluate(rule, result)
        except ERRORS as exc:
            result.update(status="UNVERIFIED", reason=str(exc))
        results.append(result)
    counts = {s: sum(r["status"] == s for r in results)
              for s in ("MATCH", "MISMATCH", "DIFFERENT_STAGE", "UNVERIFIED")}
    unused = [{"source": sid, "key": key} for sid, rows in data.items() for key in rows if (sid, key) not in used]
    return dict(schema_version=1, counts=counts, results=results, blocked_sources=blocked,
                unmapped_count=len(unused), unmapped_sample=unused[:30],
                scope="Только заданные пары. Снимки и основания утверждения требуют проверки инженером.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("spec", type=Path)
    args = parser.parse_args()
    try:
        report = compare(args.project, memory.decode(args.spec.read_bytes()))
    except ERRORS as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    counts = report["counts"]
    if report["blocked_sources"] or counts["UNVERIFIED"] or counts["DIFFERENT_STAGE"]:
        return 2
    return int(bool(counts["MISMATCH"]))


if __name__ == "__main__":
    sys.exit(main())
