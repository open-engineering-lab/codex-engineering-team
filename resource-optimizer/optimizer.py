import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import profiles
from contextlib import contextmanager, closing

FOLDER = "resource-optimizer"
TOPICS = {
    "Состав и ответственность": ("roles.md", "При выборе инженерной роли"),
    "Автоматическое использование Windows MCP": ("windows.md", "Перед работой с локальным интерфейсом Windows"),
    "Автоматическое использование ExcelMcp": ("excel.md", "Перед работой через установленный Excel"),
    "Состояние подключения nanoCAD-MCP": ("nanocad.md", "Перед работой с nanoCAD"),
}
MARKER = "<!-- resource-optimizer:"

def sha(blob):
    return hashlib.sha256(blob).hexdigest()

def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".optimizer-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)

def write_json(path, value):
    write(path, json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"))

@contextmanager
def lock(root):
    root.mkdir(exist_ok=True, parents=True)
    with (root / "control.lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield

def manifest(source):
    raw = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    files = raw["files"]
    required = {"optimizer.py", "VERSION", "context-guide.md", "local_ops.py", "metrics.py"}
    if not required <= files.keys():
        raise ValueError("Неполный комплект.")
    for name, digest in files.items():
        if not re.fullmatch(r"[a-zA-Z0-9._-]+", name) or name in {".", ".."}:
            raise ValueError("Недопустимый путь в манифесте.")
        if sha((source / name).read_bytes()) != digest:
            raise ValueError(f"Контрольная сумма не совпала: {name}")
    return raw

def snapshot_router(home, root):
    db = home / "adaptive-engineering-router" / "routes.sqlite3"
    if not db.is_file():
        return "absent"
    root.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=root, suffix=".sqlite3")
    os.close(fd)
    try:
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(temp)) as dst:
                src.backup(dst)
                if dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("Снимок базы AER не прошёл integrity_check.")
        os.replace(temp, root / "router-before.sqlite3")
    finally:
        Path(temp).unlink(missing_ok=True)
    return "ok"

def replacements(original):
    newline = "\r\n" if "\r\n" in original else "\n"
    edits = []
    for heading, (filename, trigger) in TOPICS.items():
        matches = list(re.finditer(
            r"(?m)^## " + re.escape(heading) + r"\r?\n(?:(?!^#{1,2} ).|\n)*",
            original,
        ))
        if len(matches) != 1:
            continue
        old = matches[0].group()
        new = newline.join([
            f"{MARKER}{filename}:start -->",
            f"## {heading}",
            f"{trigger} прочти и примени `resource-optimizer/state/guides/{filename}` из CODEX_HOME.",
            f"{MARKER}{filename}:end -->", "", "",
        ])
        edits.append({"old": old, "new": new, "guide": filename})
    new = newline.join([
        f"{MARKER}workflow:start -->",
        "## Экономия контекста и локальные операции",
        "Перед разрешённым делегированием или продолжением длительной инженерной задачи прочти `resource-optimizer/context-guide.md` из CODEX_HOME.",
        "Для повторного извлечения сведений из сохранённых файлов используй локальные операции Resource Optimizer. При неопределённом состоянии открытой книги или чертежа используй актуальные данные приложения.",
        f"{MARKER}workflow:end -->", "",
    ])
    return edits, new

def switch(home, state, enable):
    target = home / "AGENTS.md"
    journal = json.loads((state / "migration.json").read_text(encoding="utf-8"))
    data = target.read_bytes()
    text = data.decode("utf-8")
    initial = text
    for entry in journal["edits"]:
        old, new = entry["old"], entry["new"]
        before, after = (old, new) if enable else (new, old)
        if text.count(before) == 1 and after not in text:
            text = text.replace(before, after, 1)
        elif text.count(after) != 1 or before in text:
            raise ValueError(f"Конфликт редактирования AGENTS.md: {entry['guide']}")
    workflow = journal["workflow"]
    tag = MARKER + "workflow:"
    if enable and workflow not in text:
        if tag in text:
            raise ValueError("Изменён блок workflow в AGENTS.md.")
        text += ("\r\n" if "\r\n" in workflow else "\n") + workflow
    if not enable:
        if workflow in text:
            nl = "\r\n" if "\r\n" in workflow else "\n"
            text = text.replace(nl + workflow, "", 1) if nl + workflow in text else text.replace(workflow, "", 1)
        elif tag in text:
            raise ValueError("Изменён блок workflow в AGENTS.md.")
    if text != initial:
        write(target, text.encode("utf-8"))
    return {"agents_bytes": len(text.encode("utf-8")), "enabled": enable}

def install(home, source, root, state):
    catalog = manifest(source)
    target = home / "AGENTS.md"
    if not target.is_file():
        raise ValueError("Требуется существующий AGENTS.md.")
    legacy = {}
    if (root / "manifest.json").exists():
        previous = manifest(root)
        if previous != catalog:
            if previous["version"] != "1.0.0" or catalog["version"] != "1.1.0":
                raise ValueError("Неподдерживаемый переход версии.")
            legacy = {name: (root / name).read_bytes() for name in [*previous["files"], "manifest.json"]}
            for name, blob in legacy.items():
                write(state / "before-1.1.0" / "package" / name, blob)
            write(state / "before-1.1.0" / "AGENTS.md", target.read_bytes())
            snapshot_router(home, state / "before-1.1.0")
    journal_path = state / "migration.json"
    if not journal_path.exists():
        original = target.read_bytes()
        if MARKER.encode() in original:
            raise ValueError("Найден управляемый блок без журнала.")
        edits, workflow = replacements(original.decode("utf-8"))
        snapshot_router(home, state)
        write(state / "AGENTS.before", original)
        for e in edits:
            write(state / "guides" / e["guide"], e["old"].encode("utf-8"))
        write_json(journal_path, {"edits": edits, "workflow": workflow, "baseline_bytes": len(original)})
    phase = catalog["version"] == "1.1.0"
    edits, common = profiles.plan(home, state, True) if phase else ([], None)
    if common is not None:
        write(state / "guides/profile-mcp.md", common.encode("utf-8"))
    for path, blob, _ in edits:
        backup = state / "before-1.1.0" / "agents" / path.name
        if not backup.exists():
            write(backup, blob)
    originals = {root / name: (root / name).read_bytes() if (root / name).exists() else None
                 for name in [*catalog["files"], "manifest.json"]}
    agents_before = target.read_bytes()
    try:
        # Commit profiles only after the referenced guide has been written.
        for name in [*catalog["files"], "manifest.json"]:
            data = (source / name).read_bytes()
            if originals[root / name] != data:
                write(root / name, data)
        manifest(root)
        result = switch(home, state, True)
        for path, _, changed in edits:
            write(path, changed)
        result["profiles_changed"] = len(edits)
        return result
    except Exception:
        for path, previous in originals.items():
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                write(path, previous)
        if target.read_bytes() != agents_before:
            write(target, agents_before)
        for path, blob, _ in edits:
            if path.read_bytes() != blob:
                write(path, blob)
        raise

def main(argv=None):
    parser = argparse.ArgumentParser(description="Codex Resource Optimizer")
    parser.add_argument("--home", type=Path, default=Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"))
    parser.add_argument("command")
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    home = args.home.resolve()
    root = home / FOLDER
    state = root / "state"
    command = args.command
    source = Path(__file__).resolve().parent
    try:
        settings_path = state / "components.json"
        settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.is_file() else {}
        if command in {"enable", "disable"} and args.arguments:
            component, = args.arguments
            if component not in {"cache", "telemetry"}:
                raise ValueError("Компонент: cache или telemetry.")
            with lock(root):
                settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.is_file() else {}
                settings[component] = command == "enable"
                write_json(settings_path, settings)
            print(json.dumps(settings))
            return 0
        if command in {"install", "update", "enable", "disable", "rollback"}:
            with lock(root):
                if command in {"install", "update"}:
                    result = install(home, source, root, state)
                else:
                    catalog = manifest(root)
                    profile_edits, _ = profiles.plan(home, state, False) if command == "rollback" else ([], None)
                    result = switch(home, state, command == "enable")
                    for path, _, restored in profile_edits:
                        write(path, restored)
                    if command == "rollback":
                        for name in catalog["files"]:
                            (root / name).unlink()
                        (root / "manifest.json").unlink()
                        result["retained_local_state"] = str(state)
        elif command in {"inventory", "report", "diagnose", "status", "maintain"}:
            import metrics
            if command == "inventory":
                result = metrics.inventory(home)
            elif command in {"report", "maintain"}:
                period = next((v for v in args.arguments if v != "--markdown"), "30")
                collected = metrics.collect(home, state) if settings.get("telemetry", True) else {"disabled": True}
                result = metrics.report(home, period, state)
                if command == "maintain":
                    import local_ops
                    result["cache"] = local_ops.cache_admin(state, "cache-prune")
                if "--markdown" in args.arguments:
                    print(metrics.markdown(result))
                    return 0
                result = {"collection": collected, "report": result}
            else:
                result = {"installed": (root / "manifest.json").is_file(), "components": settings}
                if result["installed"]:
                    result["version"] = manifest(root)["version"]
                    result["workflow_enabled"] = MARKER + "workflow:start" in (home / "AGENTS.md").read_text(encoding="utf-8")
                if command == "diagnose":
                    result["inventory"] = metrics.inventory(home)
                    if (state / "migration.json").is_file():
                        journal = json.loads((state / "migration.json").read_bytes())
                        result["guide_integrity"] = {
                            item["guide"]: (state / "guides" / item["guide"]).is_file()
                            and (state / "guides" / item["guide"]).read_bytes() == item["old"].encode("utf-8")
                            for item in journal["edits"]
                        }
                    if (state / "telemetry.sqlite3").is_file():
                        with closing(sqlite3.connect(state / "telemetry.sqlite3")) as db:
                            result["telemetry_integrity"] = db.execute("PRAGMA quick_check").fetchall()
                            result["telemetry_bytes"] = (state / "telemetry.sqlite3").stat().st_size
        elif command == "local":
            import practical
            return practical.main(args.arguments)
        else:
            import local_ops
            return local_ops.main(state, [command, *args.arguments], settings.get("cache", True))
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        print(str(error), file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
