"""Local inventory and AER 1.2 telemetry integration. Standard library only."""
import ledger
import time
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import tomllib
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROUTER = "adaptive-engineering-router"
ROLLOUT_ID = re.compile(r"-([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.jsonl$")


def digest(path):
    if not path.is_file():
        return None
    data = path.read_bytes()
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def inventory(home, project=None):
    config_path = home / "config.toml"
    config = tomllib.loads(config_path.read_text(encoding="utf-8-sig")) if config_path.is_file() else {}
    router = home / ROUTER
    version = router / "VERSION"
    executable = router / "codex-executable.txt"
    codex_version = None
    if executable.is_file():
        binary = Path(executable.read_text(encoding="utf-8-sig").strip())
        if binary.is_file():
            try:
                result = subprocess.run([str(binary), "--version"], capture_output=True,
                                        text=True, timeout=10)
                if result.returncode == 0:
                    codex_version = result.stdout.strip()
            except (OSError, subprocess.TimeoutExpired):
                pass
    database = router / "routes.sqlite3"
    database_integrity = None
    if database.is_file():
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
            database_integrity = [row[0] for row in db.execute("PRAGMA quick_check")]
    scopes = [project, *project.parents] if project is not None else []
    return {
        "codex_home": str(home),
        "codex_version": codex_version,
        "router_version": version.read_text(encoding="utf-8").strip() if version.is_file() else None,
        "router_integrity": database_integrity,
        "router_mode": json.loads((router / "mode.json").read_text(encoding="utf-8"))
        if (router / "mode.json").is_file() else "adaptive",
        "agents_md": digest(home / "AGENTS.md"),
        "config_toml": digest(config_path),
        "profiles": {p.stem: digest(p) for p in sorted((home / "agents").glob("*.toml"))},
        "mcp": sorted(config.get("mcp_servers", {})),
        "plugins": sorted(config.get("plugins", {})),
        "user_skills": sorted(p.parent.name for p in (home / "skills").glob("*/SKILL.md")),
        "project_instructions": [
            {"scope_depth": depth, "name": name, **details}
            for depth, folder in enumerate(scopes)
            for name in ("AGENTS.override.md", "AGENTS.md")
            if (details := digest(folder / name)) is not None
        ],
        "native_rollouts": sum(1 for _ in (home / "sessions").glob("*/*/*/rollout-*.jsonl")),
    }


def router_call(home, command, request=None):
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(home / ROUTER / "router.py"), command],
        input=json.dumps(request or {}), capture_output=True, encoding="utf-8", timeout=60,
    )
    if result.returncode != 0:
        raise RuntimeError(f"AER {command}: exit {result.returncode}")
    return json.loads(result.stdout)


def collect(home, state, now=None):
    """Import native events once, then synchronize legacy AER completion separately."""
    now = time.time() if now is None else now
    state.mkdir(parents=True, exist_ok=True)
    stats = dict(scanned=0, recorded=0, unavailable=0, malformed=0)
    with closing(ledger.open_ledger(state)) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            for path in (home / "sessions").glob("*/*/*/rollout-*.jsonl"):
                match = ROLLOUT_ID.search(path.name)
                if match:
                    try:
                        scanned, malformed = ledger.scan(db, path, str(uuid.UUID(match[1])), now)
                    except OSError:
                        stats["unavailable"] += 1
                        continue
                    stats["scanned"] += scanned
                    stats["malformed"] += malformed
        with db:
            db.execute("BEGIN IMMEDIATE")
            # AER reads the full thread for its compatibility view, only on completion.
            for thread, attempts in db.execute(
                "SELECT thread,attempts FROM pending_v2 WHERE status='pending' AND next_try<=? ORDER BY attempts,next_try,thread LIMIT 12", (now,)
            ).fetchall():
                try:
                    recorded = router_call(home, "record_root", {"thread": thread})["recorded"]
                except (RuntimeError, subprocess.TimeoutExpired, ValueError, KeyError, OSError):
                    recorded = False
                if recorded:
                    db.execute("DELETE FROM pending_v2 WHERE thread=?", (thread,))
                else:
                    attempts += 1
                    db.execute("UPDATE pending_v2 SET attempts=?,next_try=?,status=? WHERE thread=?",
                               (attempts, now + 60 * 2**(attempts-1),
                                "unavailable" if attempts >= 4 else "pending", thread))
                stats["recorded" if recorded else "unavailable"] += 1
            stats["queue"] = dict(db.execute("SELECT status,count(*) FROM pending_v2 GROUP BY status"))
            stats["database_bytes"] = (state / "telemetry.sqlite3").stat().st_size
    return stats

def report(home, period="30", state=None):
    now = datetime.now(timezone.utc)
    period = str(period)
    if period not in {"1", "7", "30", "all"}:
        raise ValueError("period must be 1, 7, 30, or all")
    start = datetime(1970, 1, 1, tzinfo=timezone.utc) if period == "all" else now - timedelta(days=int(period))
    data = router_call(home, "report", {"since": start.isoformat(), "until": now.isoformat()})
    for group in [data["roots_by_completion"], *data["routes_by_reservation"].values()]:
        total = group["input_tokens"]
        cached = group["cached_input_tokens"]
        group["cached_share"] = (
            cached["total"] / total["total"]
            if total["total"] and cached["observed"] == total["observed"] else None
        )
    if state is not None:
        data["native_by_event_time"] = ledger.summary(state, start.timestamp(), now.timestamp())
        data["legacy_aer_overlap"] = True
    return data


def markdown(data):
    lines = [
        "# Локальный отчёт по расходу",
        "",
        f"Интервал {data['since']} – {data['until']} (UTC).",
        "",
        "| Группа | Записей | Вход | Кешированный вход | Доля кеша | Некешированный вход | Выход | Рассуждение |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    groups = [("Основные потоки", data["roots_by_completion"])]
    groups += [(f"Маршруты AER ({status})", values)
               for status, values in data["routes_by_reservation"].items()]
    for label, group in groups:
        fields = ["input_tokens", "cached_input_tokens", "uncached_input_tokens", "output_tokens", "reasoning_tokens"]
        amounts = []
        for field in fields:
            item = group[field]
            amounts.append(f"{item['total']} ({item['observed']}/{group['count']})"
                           if item["total"] is not None else "н/д")
        share = group["cached_share"]
        amounts.insert(2, f"{share:.1%}" if share is not None else "н/д")
        lines.append("| " + " | ".join([label, str(group["count"]), *amounts]) + " |")
    lines += [
        "",
        "В скобках указано число записей с доступным счётчиком из общего числа записей группы.",
        "AER относит накопительный итог основного потока к последнему захваченному завершению.",
        "Дочерние результаты относятся к моменту резервирования маршрута. Строки включают также решения без запуска.",
        "Рассуждение входит в выходные токены. Расход тарифной квоты по этому отчёту определить нельзя.",
    ]
    if "native_by_event_time" in data:
        lines.extend(["", "## Нативные события за период", "",
                      "Суммы ниже учитываются по времени событий. Таблица AER выше может включать тот же расход.",
                      "", "| Поток | Модель | Глубина | События расхода | Вызовы | Вход | Кеш | Некешированный вход | Выход | Разрывы |",
                      "|---|---|---|---:|---:|---:|---:|---:|---:|---:|"])
        for row in data["native_by_event_time"]:
            keys = ("stream","model","effort","usage_events","tool_calls","input_tokens",
                    "cached_input_tokens","uncached_input_tokens","output_tokens","discontinuities")
            lines.append("| " + " | ".join("н/д" if row[k] is None else str(row[k]) for k in keys) + " |")
    return "\n".join(lines) + "\n"
