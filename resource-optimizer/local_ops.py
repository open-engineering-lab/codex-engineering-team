"""Local read-only transformations and revision-checked checkpoints."""

import argparse
from contextlib import closing
import hashlib
import io
import json
import sqlite3
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from tempfile import NamedTemporaryFile

CACHE_COMMANDS = ("cache-status", "cache-clear", "cache-prune", "derive",
                  "checkpoint-save", "checkpoint-check")
CACHE_TTL = 7 * 86400
CACHE_BYTES = 16 * 1024 * 1024
MAX_INPUT = 64 * 1024 * 1024
ALGORITHM_VERSION = 1
XLSX_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_snapshot(path):
    with path.open("rb") as stream:
        data = stream.read(MAX_INPUT + 1)
    if len(data) > MAX_INPUT:
        raise ValueError(f"Файл превышает лимит {MAX_INPUT} байт: {path.name}")
    return data


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def connect(root):
    root.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(root / "cache.sqlite3", timeout=10)
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS cache (
            key TEXT PRIMARY KEY, payload BLOB NOT NULL,
            digest TEXT NOT NULL, accessed INTEGER NOT NULL,
            expires INTEGER NOT NULL
        )""")
        conn.execute("CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, n INTEGER NOT NULL)")
        conn.commit()
        return conn
    except BaseException:
        conn.close()
        raise


def count(conn, name):
    conn.execute(
        "INSERT INTO counters VALUES (?,1) ON CONFLICT(name) DO UPDATE SET n=n+1",
        (name,),
    )


def prune(conn, now):
    conn.execute("DELETE FROM cache WHERE expires <= ?", (now,))
    conn.execute("""DELETE FROM cache WHERE key IN (
        SELECT key FROM (
            SELECT key, sum(length(payload) + 256)
              OVER (ORDER BY accessed DESC, key) AS total FROM cache
        ) WHERE total > ?
    )""", (CACHE_BYTES,))


def read_xml(archive, name):
    if archive.getinfo(name).file_size > MAX_INPUT:
        raise ValueError(f"Превышен лимит распаковки: {name}")
    return ET.fromstring(archive.read(name))


def derive(operation, data, encoding):
    if operation == "metadata":
        return {"sha256": sha(data), "bytes": len(data)}
    if operation == "text":
        return data.decode(encoding)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        workbook = read_xml(archive, "xl/workbook.xml")
        sheets = [
            {"name": sheet.attrib["name"], "state": sheet.get("state", "visible")}
            for sheet in workbook.findall("m:sheets/m:sheet", XLSX_NS)
        ]
        if operation == "sheets":
            return sheets
        formulas = {}
        remaining = MAX_INPUT
        for member in archive.infolist():
            name = member.filename
            if name.startswith("xl/worksheets/") and name.count("/") == 2 and name.endswith(".xml"):
                remaining -= member.file_size
                if remaining < 0:
                    raise ValueError("Листы XLSX превышают лимит распаковки")
                sheet = read_xml(archive, name)
                formulas[name] = [
                    {"cell": cell.get("r"), "formula": formula.text, "attributes": formula.attrib}
                    for cell in sheet.findall(".//m:c", XLSX_NS)
                    for formula in cell.findall("m:f", XLSX_NS)
                ]
        return {"sheets": sheets, "formulas_by_xml_member": formulas}


def lookup(root, key, calculate):
    now = int(time.time())
    with closing(connect(root)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            prune(conn, now)
            cached = conn.execute("SELECT payload,digest FROM cache WHERE key=?", (key,)).fetchone()
            if cached and sha(cached[0]) == cached[1]:
                count(conn, "hits")
                conn.execute("UPDATE cache SET accessed=? WHERE key=?", (now, key))
                return json.loads(cached[0]), True
            if cached:
                count(conn, "corrupt")
                conn.execute("DELETE FROM cache WHERE key=?", (key,))
            count(conn, "misses")
        value = calculate()
        payload = encode(value).encode("utf-8")
        if len(payload) + 256 <= CACHE_BYTES:
            with conn:
                conn.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?,?,?)",
                             (key, payload, sha(payload), now, now + CACHE_TTL))
                prune(conn, now)
        return value, False


def derive_command(root, args, enabled=True):
    path = args.file.resolve(strict=True)
    data = read_snapshot(path)
    calculate = lambda: derive(args.operation, data, args.encoding)
    if not enabled or args.no_cache or not args.saved_snapshot:
        return {"cache": "bypass", "result": calculate()}
    stamps = []
    for dependency in args.dep:
        dependency = dependency.resolve(strict=True)
        stamps.append([str(dependency), file_hash(dependency)])
    key = sha(encode({
        "algorithm": ALGORITHM_VERSION, "tool": "codex-resource-optimizer/1.0.0",
        "workspace": str(Path.cwd().resolve()), "source": str(path),
        "hash": sha(data), "operation": args.operation, "encoding": args.encoding,
        "revision": args.revision, "standard": args.standard, "dependencies": sorted(stamps),
    }).encode("utf-8"))
    value, hit = lookup(root, key, calculate)
    return {"cache": "hit" if hit else "miss", "result": value}


def fingerprints(files):
    return {str(path.resolve(strict=True)): file_hash(path) for path in files}


def checkpoint_save(args):
    record = json.loads(read_snapshot(args.state).decode("utf-8-sig"))
    if not isinstance(record, dict) or not record.get("goal") or not record.get("revision"):
        raise ValueError("Состояние должно содержать goal и revision")
    payload = encode({"version": 1, "state": record, "files": fingerprints(args.file)})
    target = args.checkpoint.resolve()
    inputs = [args.state.resolve(), *(path.resolve() for path in args.file)]
    if target in inputs:
        raise ValueError("Контрольная точка совпадает с исходным файлом")
    if target.exists():
        previous = json.loads(read_snapshot(target).decode("utf-8"))
        if previous.get("version") != 1 or "state" not in previous or "files" not in previous:
            raise ValueError("Путь занят другим файлом")
    with NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(payload + "\n")
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return {"checkpoint": str(target), "files": len(inputs) - 1}


def checkpoint_check(path):
    payload = json.loads(read_snapshot(path).decode("utf-8"))
    if payload["version"] != 1:
        raise ValueError("Неизвестная версия контрольной точки")
    changed = []
    for filename, digest in payload["files"].items():
        try:
            matches = file_hash(Path(filename)) == digest
        except OSError:
            matches = False
        if not matches:
            changed.append(filename)
    return {"current": not changed, "changed": changed,
            "state": payload["state"] if not changed else None}


def cache_admin(root, command):
    with closing(connect(root)) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            prune(conn, int(time.time()))
            if command == "cache-clear":
                conn.execute("DELETE FROM cache")
            entries, size = conn.execute(
                "SELECT count(*), coalesce(sum(length(payload)),0) FROM cache"
            ).fetchone()
            counters = dict(conn.execute("SELECT name,n FROM counters"))
            bad = sum(sha(payload) != digest for payload, digest in
                      conn.execute("SELECT payload,digest FROM cache"))
            return {"entries": entries, "payload_bytes": size, "counters": counters,
                    "bad_payloads": bad,
                    "integrity": [row[0] for row in conn.execute("PRAGMA quick_check")]}


def main(state_dir: Path, argv: list[str], cache_enabled=True) -> int:
    parser = argparse.ArgumentParser(prog="optimizer")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in CACHE_COMMANDS[:3]:
        sub.add_parser(name)
    cmd = sub.add_parser("derive")
    cmd.add_argument("operation", choices=("metadata", "text", "sheets", "formulas"))
    cmd.add_argument("file", type=Path)
    cmd.add_argument("--dep", action="append", type=Path, default=[])
    cmd.add_argument("--encoding", default="utf-8-sig")
    cmd.add_argument("--revision", default="")
    cmd.add_argument("--standard", default="")
    cmd.add_argument("--no-cache", action="store_true")
    cmd.add_argument("--saved-snapshot", action="store_true",
                     help="Использовать только сохранённый снимок, независимо от открытого приложения")
    cmd = sub.add_parser("checkpoint-save")
    cmd.add_argument("checkpoint", type=Path)
    cmd.add_argument("state", type=Path)
    cmd.add_argument("--file", type=Path, action="append", required=True)
    cmd = sub.add_parser("checkpoint-check")
    cmd.add_argument("checkpoint", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "derive":
            result = derive_command(state_dir, args, cache_enabled)
        elif args.command == "checkpoint-save":
            result = checkpoint_save(args)
        elif args.command == "checkpoint-check":
            result = checkpoint_check(args.checkpoint)
        else:
            result = cache_admin(state_dir, args.command)
    except (OSError, sqlite3.Error, ValueError, LookupError, TypeError, ET.ParseError,
            zipfile.BadZipFile) as exc:
        parser.exit(2, f"{exc}\n")
    print(encode(result))
    return int(result.get("current") is False
               or result.get("bad_payloads", 0) > 0
               or result.get("integrity", ["ok"]) != ["ok"])

