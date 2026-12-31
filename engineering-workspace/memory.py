"""Запись инженерной памяти в реестр Engineering Workspace версии 1."""
import argparse
import copy
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid


DEPENDENCY_KIND = "dependency_baseline"
DEPENDENCY_PREFIX = "dependency/"
GROUPS = ("documents", "decisions", "parameters", "assumptions", "open_items", "calculations",
          "verification", "next_tasks", "changes")
EXTRA_GROUPS = ("assumptions", "calculations", "verification", "next_tasks", "changes")
HOME_DIR = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
EW_PATH = HOME_DIR / "engineering-workspace" / "ew.py"
spec = importlib.util.spec_from_file_location("installed_engineering_workspace", EW_PATH)
ew = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ew)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Повторный ключ JSON: {key}")
        obj[key] = value
    return obj


def decode(raw):
    def invalid(value):
        raise ValueError(f"Недопустимое число JSON: {value}")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys, parse_constant=invalid)


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def registry(project):
    root = Path(project).resolve(strict=True)
    path = root / ew.PROJECT
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("Ожидается обычный файл реестра в каталоге проекта.")
    return root, path


def base_state(raw):
    state = decode(raw)
    if not isinstance(state, dict) or type(state.get("schema_version")) is not int or state["schema_version"] != 1:
        raise ValueError("Ожидается реестр версии 1.")
    rev = state.get("memory_revision", 0)
    if type(rev) is not int or rev < 0:
        raise ValueError("Некорректная ревизия реестра.")
    return state, rev


def status(project):
    _, path = registry(project)
    raw = path.read_bytes()
    _, rev = base_state(raw)
    return {"path": str(path), "revision": rev, "sha256": digest(raw)}


@contextmanager
def writer_lock(folder):
    # Системная блокировка снимается также при аварийном завершении процесса.
    with (folder / "project.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def save_copy(folder, name, raw):
    target = folder / name
    try:
        with target.open("xb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
    except FileExistsError:
        pass
    if target.read_bytes() != raw:
        raise OSError(f"Ошибка проверки копии {target}")
    return target


def merge(existing, patch):
    result = copy.deepcopy(existing)
    for key, value in patch.items():
        if isinstance(result.get(key), dict) and isinstance(value, dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = value
    return result


def put(project, group, record, expected_sha, *, backup_root=None):
    return _put(project, group, record, expected_sha, backup_root=backup_root)


def put_dependency_baseline(project, record, expected_sha):
    return _put(project, "verification", record, expected_sha, dependency_baseline=True)


def _put(project, group, record, expected_sha, *, backup_root=None, dependency_baseline=False):
    if group not in GROUPS or not isinstance(record, dict) or not ew.nonempty(record.get("id")) or len(record) < 2:
        raise ValueError("Нужны группа, строковый id и содержимое записи.")
    root, path = registry(project)
    key = digest(os.path.normcase(str(root)).encode("utf-8"))
    folder = (backup_root or HOME_DIR / "engineering-workspace-backups") / key
    folder.mkdir(parents=True, exist_ok=True)
    with writer_lock(folder):
        raw = path.read_bytes()
        before_sha = digest(raw)
        if before_sha != expected_sha.lower():
            raise ValueError("SHA-256 изменился. Перечитайте реестр и согласуйте правку.")
        state, rev = base_state(raw)
        malformed = []
        for key in EXTRA_GROUPS:
            if key in state:
                ew.rows(state, key, malformed)
        if malformed:
            raise ValueError("\n".join(malformed))
        rows = state.setdefault(group, [])
        if not isinstance(rows, list):
            raise ValueError(f"{group}: ожидается список")
        matches = [i for i, row in enumerate(rows) if isinstance(row, dict) and row.get("id") == record["id"]]
        if len(matches) > 1:
            raise ValueError(f"Повторный ID: {record['id']}")
        old = rows[matches[0]] if matches else None
        if group == "verification":
            reserved = (record["id"].startswith(DEPENDENCY_PREFIX)
                        or record.get("kind") == DEPENDENCY_KIND
                        or (old is not None and old.get("kind") == DEPENDENCY_KIND))
            if reserved and not dependency_baseline:
                raise ValueError("Снимок зависимостей записывается командой dependencies.py bind.")
        new = copy.deepcopy(record) if dependency_baseline else merge(old or {}, record)
        if group == "parameters":
            from model_types import validate_parameter
            validate_parameter(new, documents=state.get("documents", []))
        if group == "changes":
            if record.get("kind") in ("parameter_change", "record_change"):
                raise ValueError("Служебную историю формирует программа.")
            if old is not None and encode(old) != encode(new):
                raise ValueError("Журнал изменений допускает только добавление записей.")
            if old is not None and old.get("kind") in ("parameter_change", "record_change"):
                raise ValueError("История доступна только для чтения.")
        if old is None:
            rows.append(new)
        else:
            rows[matches[0]] = new
        errors, warnings = ew.check(root, state)
        if errors:
            raise ValueError("\n".join(errors))
        result = {"path": str(path), "revision": rev, "sha256": before_sha, "warnings": warnings, "changed": False}
        if old is not None and encode(old) == encode(new):
            return result
        if group == "parameters" or (old is not None and group != "changes"):
            history = state.setdefault("changes", [])
            entry = {"id": str(uuid.uuid4()), "kind": "record_change", "group": group,
                     "record_id": new["id"], "revision": rev + 1,
                     "time_utc": datetime.now(timezone.utc).isoformat(),
                     "before": old, "after": copy.deepcopy(new)}
            if group == "parameters":
                entry.update(kind="parameter_change", parameter_id=new["id"])
            history.append(entry)
        state["memory_revision"] = rev + 1
        candidate = encode(state)
        backup = save_copy(folder, f"r{rev}-{before_sha}.json", raw)
        with tempfile.NamedTemporaryFile(prefix=".memory-", suffix=".tmp", dir=path.parent, delete=False) as tmp:
            temp_path = Path(tmp.name)
        try:
            with temp_path.open("wb") as out:
                out.write(candidate)
                out.flush()
                os.fsync(out.fileno())
            if temp_path.read_bytes() != candidate:
                raise OSError("Ошибка проверки временного файла.")
            if path.read_bytes() != raw:
                proposal = save_copy(folder, f"conflict-{digest(candidate)}.json", candidate)
                raise ValueError(f"Обнаружена параллельная запись. Вариант для слияния: {proposal}")
            os.replace(temp_path, path)
            if path.read_bytes() != candidate:
                proposal = save_copy(folder, f"conflict-{digest(candidate)}.json", candidate)
                raise OSError(f"Реестр изменился после записи. Сохранённый вариант: {proposal}")
        finally:
            temp_path.unlink(missing_ok=True)
        result.update(revision=rev + 1, sha256=digest(candidate), changed=True, backup=str(backup))
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="ревизия и SHA-256 реестра").add_argument("project")
    write = commands.add_parser("put", help="добавить запись или обновить поля по id")
    write.add_argument("project")
    write.add_argument("group", choices=GROUPS)
    write.add_argument("--json-file", type=Path, required=True, help="UTF-8 JSON с полем id")
    write.add_argument("--expect-sha256", required=True, help="SHA-256 из status")
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            result = status(args.project)
        else:
            result = put(args.project, args.group, decode(args.json_file.read_bytes()), args.expect_sha256)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
