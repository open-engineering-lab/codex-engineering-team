"""Install/update/rollback the global router without altering Codex config."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tomllib
import uuid

SOURCE = Path(__file__).resolve().parent
PAYLOAD = ("router.py", "app_server.py", "mcp_entry.py", "route-guide.md", "install.py", "telemetry.py", "VERSION", "manifest.json", "SHA256SUMS")
START = b"<!-- adaptive-engineering-router:start -->"
END = b"<!-- adaptive-engineering-router:end -->"
BOM = b"\xef\xbb\xbf"
MCP_START = b"\n\n# adaptive-engineering-router:mcp:start\n"
MCP_END = b"# adaptive-engineering-router:mcp:end\n"


def atomic(path, content):
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    try:
        tmp.write_bytes(content)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def without_router(content):
    if START not in content and END not in content:
        return content
    prefix = BOM if content.startswith(BOM) else b""
    if not content.startswith(prefix + START) or content.count(START) != 1 or content.count(END) != 1:
        raise ValueError("unexpected global instruction markers")
    left = content.split(END, 1)[1]
    if not left.startswith(b"\n\n"):
        raise ValueError("unexpected global instruction separator")
    return prefix + left[2:]


def instructions(root):
    base = (root / "adaptive-engineering-router").as_posix()
    python = Path(sys.executable).as_posix()
    return f"""<!-- adaptive-engineering-router:start -->
## Маршрутизация инженерных субагентов

При разрешённом делегировании прочти один раз на задачу `{base}/route-guide.md`. Перед запуском именованного специалиста получи маршрут через MCP `adaptive_engineering_router` или `& '{python}' -X utf8 '{base}/router.py' <команда>`. Для независимых этапов используй пакет. Уровень 0 выполняй самостоятельно.
<!-- adaptive-engineering-router:end -->

""".encode()


def remove_mcp(config):
    if MCP_START not in config and MCP_END not in config:
        return config
    before, after = config.split(MCP_START, 1)
    if MCP_START in after or after.count(MCP_END) != 1:
        raise ValueError("unexpected router MCP markers")
    return before + after.split(MCP_END, 1)[1]


def mcp_config(config, target):
    parsed = tomllib.loads(config.decode("utf-8-sig"))
    if "adaptive_engineering_router" in parsed.get("mcp_servers", {}):
        raise ValueError("MCP name already in use")
    command = json.dumps(Path(sys.executable).as_posix(), ensure_ascii=False)
    args = json.dumps(["-X", "utf8", (target / "mcp_entry.py").as_posix()], ensure_ascii=False)
    new = config + MCP_START + (
        f"[mcp_servers.adaptive_engineering_router]\ncommand = {command}\nargs = {args}\n"
    ).encode() + MCP_END
    tomllib.loads(new.decode("utf-8-sig"))
    return new


def verified_payload():
    manifest_file = SOURCE / "manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    version = (SOURCE / "VERSION").read_text().strip()
    if manifest["version"] != version:
        raise ValueError("version mismatch")
    for name, expected in manifest["sha256"].items():
        if Path(name).name != name or digest((SOURCE / name).read_bytes()) != expected:
            raise ValueError("package hash mismatch")
    if set(PAYLOAD) - {"manifest.json", "SHA256SUMS"} - manifest["sha256"].keys():
        raise ValueError("incomplete manifest")
    sums = "".join(f"{value}  {name}\n" for name,value in sorted({
        **manifest["sha256"], "manifest.json": digest(manifest_file.read_bytes())
    }.items()))
    if (SOURCE / "SHA256SUMS").read_text(encoding="ascii") != sums:
        raise ValueError("invalid SHA256SUMS")


def snapshot_journal(source, dest):
    if not source.exists():
        return
    src = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("backup journal failed integrity check")
    finally:
        dst.close()
        src.close()


def restore_update(root, target, instruction, current, backup, restore_journal):
    backup = backup.resolve()
    if backup.parent != root or not backup.name.startswith("adaptive-engineering-router-backup-"):
        raise ValueError("invalid backup path")
    metadata = json.loads((backup / "update.json").read_text(encoding="utf-8"))
    if not metadata["update"] or not (target / "install-state.json").is_file():
        raise ValueError("backup does not describe an update")
    old_agents = (backup / "AGENTS.md").read_bytes()
    old_prefix = old_agents[:old_agents.index(END)+len(END)+2]
    current_suffix = without_router(current)
    if START not in current:
        raise ValueError("router marker disappeared")
    if old_prefix.startswith(BOM) and current_suffix.startswith(BOM):
        current_suffix = current_suffix[len(BOM):]
    names = (*PAYLOAD, "install-state.json", "codex-executable.txt")
    prior = {name:(backup / name).read_bytes() for name in names if (backup / name).is_file()}
    if not set(("router.py", "install-state.json", "mcp_entry.py")) <= prior.keys():
        raise ValueError("incomplete backup")
    if any(digest(data) != metadata["files"].get(name) for name,data in prior.items()) or \
            prior.keys() != metadata["files"].keys() or digest(old_agents) != metadata["agents"]:
        raise ValueError("backup hash mismatch")
    archive = root / f"adaptive-engineering-router-restore-{uuid.uuid4().hex[:12]}"
    archive.mkdir()
    (archive / "AGENTS.md").write_bytes(current)
    for name in names:
        if (target / name).is_file():
            shutil.copyfile(target / name, archive / name)
    journal = target / "routes.sqlite3"
    saved_journal = backup / journal.name
    if restore_journal:
        if not saved_journal.is_file() or digest(saved_journal.read_bytes()) != metadata["journal"]:
            raise ValueError("backup journal missing or damaged")
        if any(journal.with_name(journal.name+suffix).exists() for suffix in ("-wal","-shm","-journal")):
            raise ValueError("stop router processes before restoring the journal")
        snapshot_journal(journal, archive / journal.name)
    try:
        for name in names:
            if name in prior:
                atomic(target / name, prior[name])
            else:
                (target / name).unlink(missing_ok=True)
        if restore_journal:
            atomic(journal, saved_journal.read_bytes())
        atomic(instruction, old_prefix + current_suffix)
    except OSError:
        for name in names:
            if (archive / name).is_file():
                atomic(target / name, (archive / name).read_bytes())
            else:
                (target / name).unlink(missing_ok=True)
        if restore_journal and (archive / journal.name).is_file():
            atomic(journal, (archive / journal.name).read_bytes())
        raise
    print(f"Restored previous router. Replaced files archived at {archive}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("install", "update", "restore-update", "rollback", "diagnose"))
    parser.add_argument("--home", type=Path, default=Path(os.environ.get("CODEX_HOME") or Path.home()/".codex"))
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--restore-journal", action="store_true")
    args = parser.parse_args()
    root = args.home.resolve()
    target = root / "adaptive-engineering-router"
    instruction = root / "AGENTS.md"
    manifest = target / "install-state.json"
    config_path = root / "config.toml"
    config = config_path.read_bytes() if config_path.is_file() else b""
    override = root / "AGENTS.override.md"
    current = instruction.read_bytes() if instruction.exists() else b""
    if args.command == "diagnose":
        version = (target / "VERSION").read_text().strip() if (target / "VERSION").is_file() else None
        print(json.dumps({"installed": manifest.is_file(), "version": version,
                          "active_instructions": START in current,
                          "global_override": override.is_file(), "mcp_configured": MCP_START in config,
                          "location": str(target)}, ensure_ascii=True))
        return
    if not root.is_dir():
        parser.error("Codex directory missing")
    if args.command == "restore-update":
        if args.backup is None:
            parser.error("--backup is required")
        restore_update(root,target,instruction,current,args.backup,args.restore_journal)
        return
    if args.command == "rollback":
        if not manifest.is_file():
            parser.error("no router installation")
        prior = json.loads(manifest.read_text())
        restored = without_router(current)
        config_restored = remove_mcp(config)
        if config_restored != config:
            if config_restored or prior.get("had_config"):
                atomic(config_path, config_restored)
            else:
                config_path.unlink(missing_ok=True)
        if restored or prior["had_agents"]:
            atomic(instruction, restored)
        else:
            instruction.unlink(missing_ok=True)
        archive = root / f"adaptive-engineering-router-rollback-{uuid.uuid4().hex[:12]}"
        try:
            target.rename(archive)
        except OSError:
            atomic(instruction, current)
            if config_restored != config:
                atomic(config_path, config)
            raise
        print(f"Rolled back. Router files and journal archived at {archive}")
        return
    if override.is_file():
        parser.error("AGENTS.override.md takes precedence")
    if (args.command == "update") != manifest.is_file():
        parser.error("choose install for fresh installation or update for existing installation")
    if target.exists() and not manifest.is_file():
        parser.error("router destination already exists")
    if args.codex is None:
        from app_server import find_codex
        try:
            find_codex(target)
        except RuntimeError as exc:
            parser.error(str(exc))
    elif not args.codex.is_file() or args.codex.name.lower() != ("codex.exe" if os.name == "nt" else "codex"):
        parser.error("Invalid Codex executable")
    original = without_router(current)
    verified_payload()
    new_config = config if args.command == "update" else mcp_config(config, target)
    restore = json.loads(manifest.read_text()) if manifest.exists() else {"had_agents": instruction.exists(),
                                                                          "original_sha256": digest(original)}
    restore.setdefault("had_config", config_path.is_file())
    backup = root / f"adaptive-engineering-router-backup-{uuid.uuid4().hex[:12]}"
    backup.mkdir()
    if instruction.exists():
        (backup / "AGENTS.md").write_bytes(current)
    if config_path.exists():
        (backup / "config.toml").write_bytes(config)
    (backup / "audit.json").write_text(json.dumps({
        "agents_sha256": {p.name: digest(p.read_bytes()) for p in (root / "agents").glob("*.toml")},
        "config_sha256": digest((root / "config.toml").read_bytes()) if (root / "config.toml").exists() else None,
    }, indent=2))
    names = (*PAYLOAD, "install-state.json", "codex-executable.txt")
    old = {name: (target / name).read_bytes() for name in names if (target / name).exists()}
    for name, content in old.items():
        (backup / name).write_bytes(content)
    snapshot_journal(target / "routes.sqlite3", backup / "routes.sqlite3")
    snapshot = backup / "routes.sqlite3"
    (backup / "update.json").write_text(json.dumps({
        "update": args.command == "update", "files": {name:digest(data) for name,data in old.items()},
        "agents": digest(current), "journal": digest(snapshot.read_bytes()) if snapshot.exists() else None,
    }),encoding="utf-8")
    files = {name: (SOURCE / name).read_bytes() for name in PAYLOAD}
    if args.codex is not None:
        files["codex-executable.txt"] = str(args.codex.resolve()).encode()
    files["install-state.json"] = json.dumps(restore).encode()
    target.mkdir(exist_ok=True)
    prefix = BOM if original.startswith(BOM) else b""
    try:
        for name, content in files.items():
            atomic(target / name, content)
        if config != new_config:
            atomic(config_path, new_config)
        atomic(instruction, prefix + instructions(root) + original[len(prefix):])
    except OSError:
        if config != new_config and config_path.exists() and config_path.read_bytes() == new_config:
            if restore["had_config"] or config:
                atomic(config_path, config)
            else:
                config_path.unlink(missing_ok=True)
        for name in names:
            if name in old:
                atomic(target / name, old[name])
            else:
                (target / name).unlink(missing_ok=True)
        if not old:
            target.rmdir()
        raise
    print(f"Installed. Backup at {backup}")


if __name__ == "__main__":
    main()
