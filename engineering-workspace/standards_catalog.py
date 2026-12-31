"""EW-06. Поиск по локальным карточкам без изменения индекса и источников.

Формат индекса прежний: список id, title, tags, status, source, locator,
revision. Новая карточка дополнительно содержит kind (см. KINDS), designation,
changes (список), effective_date (ГГГГ-ММ-ДД, для литературы допустим null),
applicability, local_path, sha256, currency и references (список фрагментов).
У фрагмента обязательна page (целое с 1), возможны clause, table, formula,
text (строки). Все точные фильтры должны совпасть в одном фрагменте.

currency=current требует status=verified_source и evidence с path и sha256
отдельной локальной карточки подтверждения JSON. В ней повторяются поля
BINDING и указываются issued_by, checked_by, verified_date, source и locator
официального основания. Подтверждение относится к дате проверки. Ответственный
проверяет подлинность основания и применимость к задаче. Автоматически
проверяются только связь с редакцией, даты и целостность локальных файлов.
currency=archived соответствует status=superseded, остальные редакции без
подтверждения имеют currency=unverified. Образец данных в test_standards_catalog.py.

Пути файлов задаются относительно явно разрешённого --root либо полным путём
внутри него. Укажите несколько --root для разных каталогов. URL не открываются.
"""

import argparse
import hashlib
import json
import re
import stat
import sys
from datetime import date
from pathlib import Path, PureWindowsPath

BASE = Path(__file__).resolve().parent
DEFAULT_INDEX = BASE / "knowledge" / "index.json"
if BASE.name == "engineering-workspace-dev":
    DEFAULT_INDEX = BASE.with_name("engineering-workspace") / "knowledge" / "index.json"

KINDS = ("sp", "gost", "snip", "manual", "textbook", "publication",
         "technical_guide", "project_method")
STATUS = ("pending", "verified_source", "superseded", "workflow", "tested_math")
BINDING = ("designation", "revision", "changes", "effective_date", "sha256", "currency")
DETAILS = ("clause", "table", "formula")
EXTENDED = {"kind", "designation", "changes", "effective_date", "local_path",
            "sha256", "currency", "references", "evidence"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _require(row, *keys):
    if not isinstance(row, dict):
        raise ValueError("Ожидается объект JSON.")
    for key in keys:
        if not _text(row.get(key)):
            raise ValueError(f"{key}: нужна непустая строка.")


def _date(value):
    if not _text(value) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Ожидается дата ГГГГ-ММ-ДД.")
    return date.fromisoformat(value)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Повтор поля {key}.")
        result[key] = value
    return result


def _parse(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)


def _validate(row):
    _require(row, "id", "title", "source", "revision", "locator")
    tags = row.get("tags")
    if not isinstance(tags, list) or not all(map(_text, tags)):
        raise ValueError("tags: нужен список строк.")
    if row.get("status") not in STATUS:
        raise ValueError("Неизвестный status.")
    if not EXTENDED.intersection(row):
        return
    _require(row, "kind", "designation", "applicability", "local_path", "sha256")
    if row["kind"] not in KINDS:
        raise ValueError("Неизвестный kind.")
    if not re.fullmatch(r"[a-fA-F0-9]{64}", row["sha256"]):
        raise ValueError("Некорректный sha256.")
    changes = row.get("changes")
    if not isinstance(changes, list) or not all(map(_text, changes)):
        raise ValueError("changes: нужен список строк.")
    if "effective_date" not in row or row["effective_date"] is not None or row["kind"] in KINDS[:3]:
        _date(row.get("effective_date"))
    currency = row.get("currency")
    if currency not in ("current", "archived", "unverified"):
        raise ValueError("Некорректный currency.")
    if (currency == "archived") != (row["status"] == "superseded"):
        raise ValueError("Архивная запись требует одновременно archived и superseded.")
    if row["status"] in ("workflow", "tested_math"):
        raise ValueError("Для документов нужен pending, verified_source либо superseded.")
    refs = row.get("references")
    if not isinstance(refs, list) or not refs:
        raise ValueError("references: укажите хотя бы один фрагмент.")
    for ref in refs:
        if not isinstance(ref, dict) or type(ref.get("page")) is not int or ref["page"] < 1:
            raise ValueError("page: нужен целый номер страницы от 1.")
        for key in (*DETAILS, "text"):
            if key in ref:
                _require(ref, key)


def _roots(roots):
    result = []
    for value in roots:
        if not str(value).strip() or PureWindowsPath(value).drive.startswith("\\\\"):
            raise ValueError("Разрешены только локальные каталоги.")
        root = Path(value).resolve(strict=True)
        if not root.is_dir() or root.drive.startswith("\\\\"):
            raise ValueError("Нужен существующий локальный каталог.")
        if root not in result:
            result.append(root)
    return result


def _locate(name, roots):
    if not roots:
        raise ValueError("Для проверки файла нужен явный --root.")
    path = Path(name)
    win = PureWindowsPath(name)
    if (win.drive.startswith("\\\\") or ".." in win.parts or win.is_reserved()
            or ":" in name[len(win.drive):] or (win.drive and not path.is_absolute())
            or (path.anchor and not path.is_absolute())):
        raise ValueError("Недопустимый локальный путь.")
    matches = set()
    for root in roots:
        candidate = root / path
        if not candidate.is_relative_to(root):
            continue
        here = root
        try:
            for part in candidate.relative_to(root).parts:
                here /= part
                info = here.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError("Переход по ссылке запрещён.")
            resolved = here.resolve(strict=True)
            if resolved.is_relative_to(root) and resolved.is_file():
                matches.add(resolved)
        except FileNotFoundError:
            continue
    if len(matches) != 1:
        raise ValueError("Файл отсутствует в разрешённых каталогах или задан неоднозначно.")
    return matches.pop()


def _verify(row, roots, result):
    path = _locate(row["local_path"], roots)
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    result["actual_sha256"] = actual
    if actual != row["sha256"].lower():
        raise ValueError("SHA-256 документа не совпадает.")
    result["file_verified"] = True
    result["file_uri"] = path.as_uri()
    if row["currency"] != "current":
        return
    if row["status"] != "verified_source":
        raise ValueError("Для current требуется verified_source.")
    evidence = row.get("evidence")
    if not isinstance(evidence, dict):
        raise ValueError("Для current требуется evidence.")
    _require(evidence, "path", "sha256")
    proof = _locate(evidence["path"], roots)
    if proof.samefile(path) or proof.stat().st_size > 1024 * 1024:
        raise ValueError("Нужна отдельная карточка подтверждения до 1 МиБ.")
    raw = proof.read_bytes()
    if hashlib.sha256(raw).hexdigest() != evidence["sha256"].lower():
        raise ValueError("SHA-256 подтверждения не совпадает.")
    basis = _parse(raw)
    _require(basis, "issued_by", "checked_by", "verified_date", "source", "locator")
    for key in BINDING:
        if key not in basis or basis[key] != row[key]:
            raise ValueError(f"Подтверждение не соответствует редакции по полю {key}.")
    verified = _date(basis["verified_date"])
    if verified > date.today() or (row["effective_date"] and verified < _date(row["effective_date"])):
        raise ValueError("Дата подтверждения в будущем или раньше введения документа.")
    result["basis"] = {k: basis[k] for k in ("issued_by", "checked_by", "source", "locator")}
    result.update(currency="current", as_of=verified.isoformat(),
                  evidence_uri=proof.as_uri(), evidence_sha256=evidence["sha256"])


def inspect_catalog(index=DEFAULT_INDEX, roots=()):
    """Проверка один раз на документ. Ошибки файла исключают статус current."""
    roots = _roots(roots)
    cards = _parse(Path(index).read_bytes())
    if not isinstance(cards, list):
        raise ValueError("Ожидается список карточек.")
    results, seen = [], set()
    for number, row in enumerate(cards, start=1):
        try:
            _validate(row)
            identity = row["id"].strip().casefold()
            if identity in seen:
                raise ValueError(f"Повтор id {row['id']}.")
            seen.add(identity)
        except ValueError as exc:
            raise ValueError(f"Карточка {number}: {exc}") from exc
        fields = ("id", "title", "status", "source", "locator", "revision", "tags",
                  "kind", "designation", "changes", "effective_date", "applicability", "sha256")
        item = {k: row[k] for k in fields if k in row}
        item.update(legacy="kind" not in row, file_verified=False,
                    currency="archived" if row["status"] == "superseded" else "unverified")
        if not item["legacy"]:
            try:
                _verify(row, roots, item)
            except (ValueError, OSError, RuntimeError) as exc:
                item["error"] = str(exc)
        item["references"] = row.get("references", [{}])
        results.append(item)
    return results


def search(cards, query="", *, id=None, revision=None, page=None, clause=None,
           table=None, formula=None, include_archived=False, current_only=False, limit=20):
    filters = dict(id=id, revision=revision, page=page, clause=clause, table=table, formula=formula)
    if page is not None and (type(page) is not int or page < 1):
        raise ValueError("Укажите целый номер страницы от 1.")
    if limit < 1 or not (query.strip() or any(filters.values())):
        raise ValueError("Нужны запрос или точный фильтр и положительный лимит.")
    tokens = query.casefold().split()
    hits = []
    for card in cards:
        if (not include_archived and card["currency"] == "archived"
                or current_only and card["currency"] != "current"):
            continue
        for ref in card["references"]:
            hit = {k: v for k, v in card.items() if k != "references"}
            hit.update({k: ref[k] for k in ("page", *DETAILS, "text") if k in ref})
            if any(hit.get(k) != v for k, v in filters.items() if v is not None):
                continue
            hay = " ".join([str(hit.get(k, "")) for k in (
                "id", "title", "designation", "kind", "revision", "applicability",
                "locator", *DETAILS, "text")] + hit["tags"] + hit.get("changes", [])).casefold()
            if not all(token in hay for token in tokens):
                continue
            if "file_uri" in hit:
                hit["link"] = f"{hit['file_uri']}#page={hit['page']}"
            hits.append(hit)
            if len(hits) == limit:
                return hits
    return hits


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check")
    find = commands.add_parser("search")
    for command in (check, find):
        command.add_argument("--index", default=DEFAULT_INDEX, type=Path)
        command.add_argument("--root", action="append", default=[])
    find.add_argument("query", nargs="?", default="")
    for name in ("id", "revision", *DETAILS):
        find.add_argument("--" + name)
    find.add_argument("--page", type=int)
    find.add_argument("--limit", type=int, default=20)
    find.add_argument("--include-archived", action="store_true")
    find.add_argument("--current-only", action="store_true")
    args = vars(parser.parse_args(argv))
    command = args.pop("command")
    try:
        cards = inspect_catalog(args.pop("index"), args.pop("root"))
        failed = [dict(id=c["id"], error=c["error"]) for c in cards if "error" in c]
        if command == "search":
            data = {"hits": search(cards, **args), "errors": failed}
        else:
            data = {"cards": len(cards), "legacy": sum(c["legacy"] for c in cards),
                    "files_verified": sum(c["file_verified"] for c in cards),
                    "current": sum(c["currency"] == "current" for c in cards), "errors": failed}
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return int(bool(failed))
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
