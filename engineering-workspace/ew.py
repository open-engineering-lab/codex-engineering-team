"""Локальные утилиты инженерной памяти; не являются инженерной приёмкой."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys



BASE = Path(__file__).resolve().parent
PROJECT = Path(".engineering") / "project.json"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def dump(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def init(project, name):
    root = Path(project).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Укажите существующий каталог проекта.")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Укажите название проекта.")
    path = root / PROJECT
    path.parent.mkdir(exist_ok=True)
    if not path.parent.resolve().is_relative_to(root):
        raise ValueError("Каталог памяти находится за пределами проекта.")
    obj = load(BASE / "templates" / "project.json")
    obj["name"] = name.strip()
    dump(path, obj)
    return path


def rows(obj, key, errors):
    ans = obj.get(key)
    if not isinstance(ans, list):
        errors.append(f"{key}: должен быть список")
        return []
    valid = []
    ids = set()
    for i, row in enumerate(ans):
        if not isinstance(row, dict):
            errors.append(f"{key}[{i}]: должна быть запись")
            continue
        ident = row.get("id")
        if not isinstance(ident, str) or not ident.strip():
            errors.append(f"{key}[{i}]: отсутствует ID")
            continue
        if ident in ids:
            errors.append(f"{key}: повторный ID {ident}")
            continue
        ids.add(ident)
        valid.append(row)
    return valid


def nonempty(x):
    return isinstance(x, str) and bool(x.strip())


def inside(root, value):
    if not nonempty(value):
        raise ValueError("путь отсутствует")
    # Reject drive-qualified or UNC paths on every OS.
    if value.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", value):
        raise ValueError("ожидается относительный путь")
    rel = Path(value.replace("\\", "/"))
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("путь выходит за пределы проекта")
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise ValueError("путь выходит за пределы проекта")
    return path


def check(project, obj=None):
    """Проверка формата, происхождения и отпечатков; не проверяет расчёты."""
    root = Path(project).resolve()
    obj = load(root / PROJECT) if obj is None else obj
    errors, warnings = [], []
    if not isinstance(obj, dict):
        return ["Состояние должно быть JSON-объектом"], []
    if obj.get("schema_version") != 1:
        errors.append("Неизвестная версия схемы")
    if not nonempty(obj.get("name")):
        errors.append("Не указано название проекта")
    docs = rows(obj, "documents", errors)
    params = rows(obj, "parameters", errors)
    decisions = rows(obj, "decisions", errors)
    questions = rows(obj, "open_items", errors)
    active_series = set()
    docmap = {d["id"]:d for d in docs}
    for d in docs:
        ident = d["id"]
        for k in ("series","revision","path"):
            if not nonempty(d.get(k)):
                errors.append(f"{ident}: отсутствует {k}")
        state = d.get("status")
        if state not in ("active","draft","superseded"):
            errors.append(f"{ident}: неверный статус документа")
        if state == "active":
            series = d.get("series")
            if nonempty(series):
                series = series.strip().casefold()
                if series in active_series:
                    errors.append(f"{ident}: несколько активных ревизий одной серии")
                active_series.add(series)
            fingerprint = d.get("sha256")
            if not isinstance(fingerprint, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", fingerprint):
                errors.append(f"{ident}: отсутствует корректный SHA-256")
                fingerprint = None
            try:
                path = inside(root, d.get("path"))
                if not path.is_file():
                    errors.append(f"{ident}: активный файл не найден")
                elif fingerprint and digest(path).lower() != fingerprint.lower():
                    errors.append(f"{ident}: содержимое файла изменилось; перепроверить ревизию и зависимости")
            except (OSError, ValueError) as err:
                errors.append(f"{ident}: {err}")
    for p in params:
        ident = p["id"]
        for k in ("name","unit"):
            if not nonempty(p.get(k)):
                errors.append(f"{ident}: отсутствует {k}; для безразмерного параметра указать '1'")
        state = p.get("status")
        if state not in ("verified","assumption","conflict","pending"):
            errors.append(f"{ident}: неверный статус параметра")
        elif state != "verified":
            warnings.append(f"{ident}: параметр {state}, требуется проверка перед применением")
        else:
            if "value" not in p or p["value"] is None:
                errors.append(f"{ident}: проверенный параметр без значения")
            src = p.get("source_doc")
            if not nonempty(src) or src not in docmap or docmap[src].get("status") != "active":
                errors.append(f"{ident}: проверенный параметр без активного источника")
            if not nonempty(p.get("locator")):
                errors.append(f"{ident}: проверенный параметр без точной ссылки")
    for d in decisions:
        if not nonempty(d.get("text")) or not nonempty(d.get("source")):
            errors.append(f"{d['id']}: решение без текста или основания")
    for q in questions:
        if not nonempty(q.get("text")):
            errors.append(f"{q['id']}: вопрос без текста")
        if q.get("status") == "open":
            warnings.append(f"{q['id']}: открытый вопрос")
        elif q.get("status") != "closed":
            errors.append(f"{q['id']}: неверный статус вопроса")
    if not docs or not params:
        warnings.append("Память пока неполна: нет документов или параметров.")
    return errors, warnings


def status(project, limit):
    obj = load(Path(project) / PROJECT)
    errs = []
    ds = rows(obj, "documents", errs)
    ps = rows(obj, "parameters", errs)
    qs = rows(obj, "open_items", errs)
    dec = rows(obj, "decisions", errs)
    print(obj.get("name", "Без названия"))
    print(f"Активных документов: {sum(d.get('status')=='active' for d in ds)}; параметров: {len(ps)}; решений: {len(dec)}")
    unresolved = [f"{p['id']}: {p.get('name','')} [{p.get('status','?')}]" for p in ps if p.get("status") != "verified"]
    unresolved += [f"{q['id']}: {q.get('text','')}" for q in qs if q.get("status") != "closed"]
    print(f"Непроверенных параметров/вопросов: {len(unresolved)}")
    for row in unresolved[:limit]:
        print(" - " + row.replace("\n"," ")[:220])
    if len(unresolved) > limit:
        print(f" ... ещё {len(unresolved)-limit}")
    if errs:
        print("Формат содержит ошибки; выполните check.")
    print("Сводка метаданных; хеши не проверялись.")


def find(query, limit, index=None):
    cards = load(index or BASE / "knowledge" / "index.json")
    tokens = query.casefold().split()
    if not tokens:
        raise ValueError("Укажите поисковый запрос.")
    if limit < 1:
        raise ValueError("Лимит должен быть положительным.")
    result = []
    for c in cards:
        if c.get("status") == "superseded":
            continue
        hay = " ".join([c["id"],c["title"],*c["tags"]]).casefold()
        score = sum(t in hay for t in tokens)
        if score == len(tokens):
            result.append(c)
    return sorted(result, key=lambda c: (c["status"] == "pending", c["id"]))[:limit]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    a = sub.add_parser("init")
    a.add_argument("project"); a.add_argument("--name", required=True)
    a = sub.add_parser("status")
    a.add_argument("project"); a.add_argument("--limit", type=int, default=8)
    a = sub.add_parser("check")
    a.add_argument("project")
    a = sub.add_parser("hash")
    a.add_argument("file")
    a = sub.add_parser("search")
    a.add_argument("query"); a.add_argument("--limit", type=int, default=5)
    args = p.parse_args()
    try:
        if args.command == "init":
            print(init(args.project, args.name))
        elif args.command == "status":
            if args.limit < 1:
                raise ValueError("Лимит должен быть положительным.")
            status(args.project, args.limit)
        elif args.command == "check":
            errors, warnings = check(args.project)
            for x in errors: print("ERROR:", x)
            for x in warnings: print("REVIEW:", x)
            print(f"Целостность метаданных: {'ОШИБКИ' if errors else 'OK'}; вопросов: {len(warnings)}.")
            print("Не подтверждает корректность расчёта или готовность конструкции к выпуску.")
            return 2 if errors else (1 if warnings else 0)
        elif args.command == "hash":
            print(digest(args.file))
        elif args.command == "search":
            cards = find(args.query,args.limit)
            for c in cards:
                print(f"{c['id']} | {c['status']} | {c['title']} | {c['source']} | {c['locator']} | {c['revision']}")
            if not cards: print("Совпадений нет.")
        return 0
    except (OSError, ValueError, TypeError, KeyError) as err:
        print(f"Ошибка: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
