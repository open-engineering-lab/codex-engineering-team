"""Выборка записей реестра Engineering Workspace v1 для передачи в другой чат."""
import argparse
from collections import deque
import json
from pathlib import Path
import re
import sys

GROUPS = ("parameters", "documents", "decisions", "calculations", "verification",
          "assumptions", "open_items", "next_tasks", "changes", "history")
DEFAULT_BUDGET = 16000
INACTIVE = {"closed", "superseded", "obsolete", "archived", "cancelled", "done", "resolved"}


def encode(result):
    """Точный формат stdout с конечным LF, независимо от кодовой страницы терминала."""
    return (json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            + "\n").encode("utf-8")


def load_register(project):
    root = Path(project).resolve()
    if not root.is_dir():
        raise ValueError(f"Каталог проекта не найден: {root}")
    path = (root / ".engineering" / "project.json").resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Реестр вне проекта: {path}")
    try:
        def invalid_number(number):
            raise ValueError(f"недопустимое число {number}")
        def unique_keys(pairs):
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError("Повторный ключ JSON")
            return obj
        data = json.loads(path.read_text(encoding="utf-8-sig"), parse_constant=invalid_number,
                          object_pairs_hook=unique_keys)
    except FileNotFoundError as exc:
        raise ValueError(f"Реестр не найден: {path}") from exc
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"Невозможно прочесть JSON {path}: {exc}") from exc
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError(f"Ожидается реестр schema_version=1: {path}")
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        raise ValueError(f"В реестре отсутствует название проекта: {path}")
    return data


def values(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from values(item)
    elif isinstance(value, list):
        for item in value:
            yield from values(item)
    elif value is not None:
        yield str(value)


def catalog(data):
    entries = []
    for group in GROUPS:
        rows = data.get(group, [])
        if not isinstance(rows, list):
            raise ValueError(f"Поле {group} должно быть списком")
        seen = set()
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise ValueError(f"{group}[{index}] должна быть записью")
            ident = row.get("id")
            if group != "history" or ident is not None:
                if not isinstance(ident, str) or not ident.strip():
                    raise ValueError(f"{group}[{index}] не содержит ID")
                if ident in seen:
                    raise ValueError(f"{group}[{index}]: повторный ID {ident}")
                seen.add(ident)
            entries.append((group, row))
    return entries


def historical(group, row):
    return group in ("history", "changes") or str(row.get("status", "")).casefold() in INACTIVE


def search_rank(row, query, tokens, trusted):
    """Сначала полное совпадение ID и охват слов, затем статус и совпадения в заголовке."""
    searchable = " ".join(values(row)).casefold()
    title = " ".join(str(row.get(key, "")) for key in ("id", "name", "title", "text", "series")).casefold()
    exact = bool(query) and query == str(row.get("id", "")).casefold()
    hits = sum(word in searchable for word in tokens)
    if tokens and not (hits or exact):
        return None
    return (exact, hits, trusted, sum(word in title for word in tokens), bool(query) and query in title)


def handoff(project, query="", limit=12, *, record_id=None, groups=None,
            max_bytes=DEFAULT_BUDGET, include_history=False):
    if not 1 <= limit <= 100:
        raise ValueError("limit должен быть от 1 до 100")
    if max_bytes <= 0:
        raise ValueError("max-bytes должен быть положительным")
    if record_id is not None and (query or not record_id.strip()):
        raise ValueError("Укажите один критерий: --query либо непустой --id")
    chosen = set(GROUPS if groups is None else groups)
    if not chosen <= set(GROUPS):
        raise ValueError("Неизвестная категория: " + ", ".join(sorted(chosen - set(GROUPS))))
    data = load_register(project)
    entries = catalog(data)
    graph_results = {}
    if any(row.get("kind") == "dependency_baseline" for row in data.get("verification", []) if isinstance(row, dict)):
        from dependencies import Graph
        graph_results = Graph(project, data).results()

    def entry(group, row, *, related=False):
        result = {"group": group, "record": row}
        dependency = graph_results.get(group + "/" + row["id"])
        if dependency is not None:
            result["dependency"] = dependency
        if related:
            result["related"] = True
        return result

    active_docs = {row["id"] for group, row in entries
                   if group == "documents" and row.get("status") == "active"}
    query = query.strip().casefold()
    tokens = set(re.findall(r"[^\W_]+", query, re.UNICODE))
    direct = []
    sources = {}
    for index, (group, row) in enumerate(entries):
        if group in ("parameters", "documents"):
            sources.setdefault(row["id"], []).append(index)
        if group not in chosen:
            continue
        if record_id is not None:
            if row.get("id") == record_id:
                direct.append(((True,), index))
            continue
        if historical(group, row) and not (include_history or (group in ("history", "changes") and groups is not None)):
            continue
        status = row.get("status")
        trusted = (status == "active" or (status == "verified" and
                   (group != "parameters" or str(row.get("source_doc")) in active_docs)))
        dependency = graph_results.get(group + "/" + row["id"])
        if dependency and dependency["state"] == "requires_recheck":
            trusted = False
        rank = search_rank(row, query, tokens, trusted)
        if rank is not None and (not query or tokens or rank[0]):
            direct.append((rank, index))
    if record_id is not None and not direct:
        raise ValueError(f"Запись с ID {record_id!r} не найдена в выбранных категориях")
    direct.sort(key=lambda item: item[0], reverse=True)
    result = {"project": data["name"], "matched": len(direct), "records": [],
              "omitted": len(direct)}
    if len(encode(result)) > max_bytes:
        raise ValueError("Бюджет слишком мал для заголовка выборки")
    selected = set()
    pending = deque()
    for _, index in direct:
        if len(selected) >= limit:
            break
        group, row = entries[index]
        result["records"].append(entry(group, row))
        result["omitted"] -= 1
        if len(encode(result)) > max_bytes:
            result["records"].pop()
            result["omitted"] += 1
            continue
        selected.add(index)
        pending.append(index)
    # Только адресные ссылки на записи реестра. Внешние файлы не открываются.
    while pending and len(selected) < limit:
        index = pending.popleft()
        for field, value in entries[index][1].items():
            if field in ("id", "text", "name", "title", "value", "unit", "status", "sha256"):
                continue
            for ident in values(value):
                for source_index in sources.get(ident, ()):
                    if source_index in selected:
                        continue
                    group, row = entries[source_index]
                    result["records"].append(entry(group, row, related=True))
                    if len(encode(result)) > max_bytes:
                        result["records"].pop()
                        continue
                    selected.add(source_index)
                    pending.append(source_index)
                    if len(selected) == limit:
                        return result
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    match = parser.add_mutually_exclusive_group()
    match.add_argument("--query", default="")
    match.add_argument("--id", dest="record_id", help="точный ID с учётом регистра")
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--group", "--category", dest="groups", action="append", choices=GROUPS,
                        help="категория прямого поиска, можно повторить")
    parser.add_argument("--include-history", action="store_true", help="включить архив и закрытые записи")
    parser.add_argument("--max-bytes", "--budget", type=int, default=DEFAULT_BUDGET,
                        help="предел UTF-8 в байтах, включая LF")
    args = parser.parse_args()
    try:
        result = handoff(**vars(args))
        sys.stdout.buffer.write(encode(result))
    except (OSError, ValueError) as exc:
        parser.exit(2, f"handoff: {exc}\n")


if __name__ == "__main__":
    main()
