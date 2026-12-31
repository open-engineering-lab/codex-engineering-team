"""Local policy for native Codex engineering subagents. Python 3.11+."""
import argparse
from contextlib import closing
from datetime import datetime
from decimal import Decimal
import hashlib
import hmac
import json
import os
from pathlib import Path
import queue
import re
import secrets
import sqlite3
import sys
import time
import uuid

from app_server import Server


BASE = Path(__file__).resolve().parent
MODES = ("economy", "adaptive", "quality-first", "off")
EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")
FAILURES = ("reasoning_failed", "model_unavailable", "blocked", "unverified")
OUTCOMES = (*FAILURES, "verified", "cancelled")
CONNECTION_ERRORS = (OSError, RuntimeError, TimeoutError, queue.Empty)
IDENTIFIER = re.compile(r"[a-zA-Z0-9_.-]{1,100}\Z")


MODEL_TTL = 300
QUOTA_TTL = 15
_catalog_cache = {}


def read_models(server):
    models = {}
    cursor = None
    for _ in range(10):
        params = {"limit": 100}
        if cursor:
            params["cursor"] = cursor
        page = server.call("model/list", params)
        for model in page["data"]:
            if not model.get("hidden") and model.get("multiAgentVersion") == "v2":
                models[model["model"]] = {
                    "description": model["description"],
                    "modalities": model.get("inputModalities", []),
                    "efforts": [
                        item["reasoningEffort"] for item in model["supportedReasoningEfforts"]
                        if item["reasoningEffort"] in EFFORTS
                    ],
                }
        cursor = page.get("nextCursor")
        if not cursor:
            return models
    raise RuntimeError("model pagination")


def read_quota(server):
    limits = server.call("account/rateLimits/read")
    buckets = limits.get("rateLimitsByLimitId") or {"codex": limits["rateLimits"]}
    bucket = buckets.get("codex") or {}
    return [
        {"window": key, "used_percent": value["usedPercent"], "resets_at": value.get("resetsAt")}
        for key in ("primary", "secondary")
        if "usedPercent" in (value := bucket.get(key) or {})
    ]


def inventory(refresh=False):
    if refresh:
        _catalog_cache.clear()
    now = time.monotonic()
    models, models_until = _catalog_cache.get("models", (None, 0))
    windows, quota_until = _catalog_cache.get("quota", ([], 0))
    if now >= models_until or now >= quota_until:
        with Server() as server:
            if now >= models_until:
                models = read_models(server)
                _catalog_cache["models"] = (models, time.monotonic() + MODEL_TTL)
            if now >= quota_until:
                try:
                    windows = read_quota(server)
                except CONNECTION_ERRORS:
                    _catalog_cache.pop("quota", None)
                    windows = []
                else:
                    until_reset = min((item["resets_at"] - time.time() for item in windows
                                       if item["resets_at"] is not None), default=QUOTA_TTL)
                    _catalog_cache["quota"] = (windows, time.monotonic() +
                                               max(0, min(QUOTA_TTL, until_reset)))
    return {"models": models, "quota_used_percent": max(
        (item["used_percent"] for item in windows), default=None), "quota_windows": windows}


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS routes(
        id TEXT PRIMARY KEY, stage TEXT NOT NULL, agent TEXT NOT NULL,
        model TEXT NOT NULL, effort TEXT NOT NULL, reason TEXT NOT NULL,
        mode TEXT NOT NULL, status TEXT NOT NULL, stamp INTEGER NOT NULL,
        actual_model TEXT, actual_effort TEXT, evidence TEXT,
        input_tokens INTEGER, output_tokens INTEGER, reasoning_tokens INTEGER)""")
    db.execute("CREATE INDEX IF NOT EXISTS stage_status ON routes(stage, status)")
    db.execute("CREATE TABLE IF NOT EXISTS local_state(secret TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS root_usage(thread TEXT PRIMARY KEY, stamp REAL NOT NULL,
        input_tokens INTEGER, cached_input_tokens INTEGER, output_tokens INTEGER,
        reasoning_tokens INTEGER, elapsed_ms INTEGER)""")
    db.execute("INSERT INTO local_state SELECT ? WHERE NOT EXISTS (SELECT 1 FROM local_state)",
               (secrets.token_hex(32),))
    columns = {row[1] for row in db.execute("PRAGMA table_info(routes)")}
    additional = {
        "owner_pid": "INTEGER", "owner_created_ms": "INTEGER",
        "phase": "TEXT", "expires_ms": "INTEGER", "minimum_fit": "INTEGER", "critical": "INTEGER", "audit_for": "TEXT",
        "scope": "TEXT", "child": "TEXT", "checked": "INTEGER",
        "passed": "INTEGER", "elapsed_ms": "INTEGER", "started_ms": "INTEGER",
        "expected_parent": "TEXT", "quota_before": "REAL",
        "evaluation": "INTEGER", "cached_input_tokens": "INTEGER", "numeric_required": "INTEGER",
    }
    for name, kind in additional.items():
        if name not in columns:
            db.execute(f"ALTER TABLE routes ADD COLUMN {name} {kind}")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS routes_child ON routes(child) WHERE child IS NOT NULL")

    db.execute("""CREATE TABLE IF NOT EXISTS route_events(
        seq INTEGER PRIMARY KEY, route_id TEXT NOT NULL, stamp_ms INTEGER NOT NULL,
        state TEXT NOT NULL, reason TEXT NOT NULL)""")
    db.execute("""INSERT INTO route_events(route_id,stamp_ms,state,reason)
        SELECT id,?, 'legacy', 'migrated_pending' FROM routes
        WHERE status='pending' AND phase IS NULL""", (now_ms(),))
    db.execute("UPDATE routes SET phase='legacy' WHERE status='pending' AND phase IS NULL")


RESERVATION_MS = 120_000


def now_ms():
    return time.time_ns() // 1_000_000


def event(db, route_id, state, reason):
    db.execute("INSERT INTO route_events(route_id,stamp_ms,state,reason) VALUES(?,?,?,?)",
               (route_id, now_ms(), state, reason))


def expire_reservations(db):
    for (route_id,) in db.execute(
        "SELECT id FROM routes WHERE status='pending' AND phase='reserved' AND expires_ms<=?",
        (now_ms(),)).fetchall():
        db.execute("UPDATE routes SET status='cancelled',phase='expired' WHERE id=?", (route_id,))
        event(db, route_id, "expired", "launch_not_authorized")


def app_server_identity():
    """Optional local crash evidence. Never identify a short-lived CLI as the owner."""
    try:
        import psutil
    except ImportError:
        return None
    try:
        for proc in psutil.Process().parents():
            if proc.name().lower() in ("codex.exe", "codex") and "app-server" in proc.cmdline():
                return proc.pid, round(proc.create_time() * 1000)
    except (psutil.Error, OSError):
        pass
    return None


def owner_replaced(pid, created, started):
    if not pid or not created:
        return None
    current = app_server_identity()
    if not current or current[1] <= started:
        return None
    import psutil
    try:
        if round(psutil.Process(pid).create_time() * 1000) == created:
            return None
    except psutil.NoSuchProcess:
        pass
    except (psutil.Error, OSError):
        return None
    return current[1]


def inactive_since_restart(thread, state, restart):
    """A resumed agent can update the native index before its JSONL gets flushed."""
    if not restart or state["last"] >= restart or now_ms() - restart < RESERVATION_MS:
        return False
    indexes = list(BASE.parent.glob("state_*.sqlite"))
    if len(indexes) != 1:
        return False
    try:
        uri = indexes[0].resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.1)) as index:
            row = index.execute("SELECT updated_at_ms FROM threads WHERE id=?", (thread,)).fetchone()
            return bool(row and row[0] and row[0] < restart)
    except sqlite3.Error:
        return False


def native_log(thread):
    if str(uuid.UUID(thread)) != thread:
        raise ValueError("invalid thread id")
    home = BASE.parent
    paths = list((home / "sessions").glob(f"*/*/*/rollout-*-{thread}.jsonl"))
    paths.extend((home / "archived_sessions").glob(f"rollout-*-{thread}.jsonl"))
    if len(paths) != 1:
        raise ValueError("missing or ambiguous native log")
    return paths[0]


def native_events(path, thread):
    """Only use native records. A partial write or a concurrent change defers recovery."""
    before = path.stat()
    with path.open("rb") as stream:
        for index, line in enumerate(stream):
            if not line.endswith(b"\n"):
                raise ValueError("partial record")
            if index and not any(token in line for token in (
                    b'"event_msg"', b'"session_meta"', b'"turn_context"', b'"spawn_agent"')):
                continue
            entry = json.loads(line)
            kind, data = entry["type"], entry["payload"]
            if index == 0 and kind != "session_meta":
                raise ValueError("missing metadata")
            if kind == "session_meta" and (index or data["id"] != thread):
                raise ValueError("unexpected thread identity")
            if kind == "response_item" and data.get("type") == "function_call" and data.get("name") == "spawn_agent":
                yield "spawn_request", data, int(datetime.fromisoformat(entry["timestamp"]).timestamp() * 1000)
            if kind in ("session_meta", "event_msg", "turn_context"):
                yield kind, data, int(datetime.fromisoformat(entry["timestamp"]).timestamp() * 1000)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("log changed")


def child_state(thread, parent, agent, started):
    path = native_log(thread)
    state = {}
    for kind, data, stamp in native_events(path, thread):
        state["last"] = stamp
        typ = data.get("type")
        if kind == "session_meta":
            spawn = data["source"]["subagent"]["thread_spawn"]
            if (spawn["parent_thread_id"] != parent or data["agent_role"] != agent or
                    int(datetime.fromisoformat(data["timestamp"]).timestamp() * 1000) < started):
                raise ValueError("unrelated child")
        elif kind == "event_msg" and typ == "task_started":
            state = dict(turn=data["turn_id"], root=data.get("root_turn_id"), last=stamp)
        elif kind == "turn_context":
            state.pop("end", None)
            state.update(model=data.get("model"), effort=data.get("effort"))
        elif kind == "event_msg" and typ in ("task_complete", "turn_aborted"):
            if not state.get("turn") or data.get("turn_id") != state["turn"]:
                raise ValueError("unmatched end")
            error = data.get("error")
            code = error.get("codex_error_info") if isinstance(error, dict) else None
            state.update(end=stamp, outcome=(
                "native_abort" if typ == "turn_aborted" else
                "usage_limit_exceeded" if code == "usage_limit_exceeded" else
                "native_error" if error else "completed"))
    if "turn" not in state:
        raise ValueError("missing task start")
    state["last"] = max(state["last"], path.stat().st_mtime_ns // 1_000_000)
    return state


def parent_turns(parent):
    turns = {}
    current = None
    for kind, data, stamp in native_events(native_log(parent), parent):
        if kind == "spawn_request" and current:
            current["calls"].append(stamp)
        if kind != "event_msg":
            continue
        typ = data.get("type")
        if typ == "task_started":
            if current and not current.get("end"):
                current["end"] = stamp
                current["reason"] = "parent_superseded"
            current = turns[data["turn_id"]] = dict(start=stamp, children=[], calls=[])
        elif typ in ("turn_aborted", "task_complete") and data.get("turn_id") in turns:
            turn = turns[data["turn_id"]]
            turn["end"] = stamp
            turn["reason"] = ("parent_aborted" if typ == "turn_aborted" else
                              "parent_error" if data.get("error") else "parent_completed")
        elif typ == "item_completed" and current:
            item = data.get("item") or {}
            if item.get("type") == "SubAgentActivity" and item.get("kind") == "started":
                current["children"].append((stamp, item["agent_thread_id"]))
    return turns


def reconcile(db):
    """Return capacity from proven terminal runs. Never accept a result here."""
    parents = {}
    def turns(parent):
        if parent not in parents:
            parents[parent] = parent_turns(parent)
        return parents[parent]

    rows = db.execute("""SELECT id,expected_parent,agent,child,started_ms,owner_pid,owner_created_ms
        FROM routes WHERE status='pending' AND phase IN ('launching','running')""").fetchall()
    for rid, parent, agent, child, started, pid, created in rows:
        try:
            if not parent or not started:
                continue
            restart = owner_replaced(pid, created, started)
            reason = None
            status = "cancelled"
            state = {}
            if not child:
                # Only recover an unconfirmed spawn in an ended parent turn.
                candidates = [t for t in turns(parent).values()
                              if t["start"] <= started <= t.get("end", now_ms())]
                if len(candidates) != 1:
                    continue
                turn = candidates[0]
                if not turn.get("end") and not restart:
                    continue
                ids = [cid for stamp, cid in turn["children"] if stamp >= started and
                       not db.execute("SELECT 1 FROM routes WHERE child=?", (cid,)).fetchone()]
                if len(ids) == 1 and sum(1 for row in rows if row[1:4] == (parent, agent, None)) == 1:
                    child = ids[0]
                elif not ids and not any(s >= started for s in turn["calls"]) and (
                        restart or turn.get("reason") in ("parent_error", "parent_aborted")):
                    if now_ms() - max(turn.get("end", started), restart or 0) < RESERVATION_MS:
                        continue
                    reason = "interrupted_before_native_start"
                else:
                    continue
            if child:
                state = child_state(child, parent, agent, started)
                if state.get("end"):
                    if state["outcome"] != "completed":
                        reason = state["outcome"]
                    else:
                        turn = turns(parent).get(state.get("root"), {})
                        if turn.get("end") and turn["start"] <= started:
                            reason = turn["reason"] + "_without_finish"
                        elif inactive_since_restart(child, state, restart):
                            reason = "owner_restart_without_finish"
                        else:
                            continue  # parent may still be reviewing or arranging an audit
                        status = "unverified"
                elif inactive_since_restart(child, state, restart):
                    reason = "app_server_interrupted"
                else:
                    continue
            if not reason:
                continue
            elapsed = max(0, state["end"] - started) if state.get("end") else None
            changed = db.execute("""UPDATE routes SET status=?, phase='finished', child=?,
                elapsed_ms=?, actual_model=?, actual_effort=?, evidence=?
                WHERE id=? AND status='pending'""",
                (status, child, elapsed, state.get("model"), state.get("effort"),
                 "native_reconciliation", rid))
            if changed.rowcount:
                event(db, rid, status, reason)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            # Missing, incomplete or inconsistent evidence is never a timeout.
            continue


def lifecycle(db, operation, request):
    route_id = request["id"]
    row = db.execute("""SELECT phase,expected_parent,child,agent,started_ms FROM routes
                        WHERE id=? AND status='pending'""", (route_id,)).fetchone()
    if row is None:
        return {"updated": False, "reason": "route_not_pending"}
    phase, parent, child, agent, started = row
    if operation == "release_lost":
        if request.get("confirm") != route_id:
            raise ValueError("explicit route ID confirmation required")
        note = request.get("reason", "").strip()
        if not 12 <= len(note) <= 300:
            raise ValueError("document the administrative evidence")
        if phase not in ("legacy", "launching") or child:
            return {"updated": False, "reason": "potentially_active_bound_child"}
        db.execute("UPDATE routes SET status='cancelled',phase='released' WHERE id=?", (route_id,))
        event(db, route_id, "released", note)
        return {"updated": True, "phase": "released"}
    if not parent or request.get("parent") != parent:
        return {"updated": False, "reason": "parent_mismatch"}
    if operation == "authorize_launch":
        if phase != "reserved":
            return {"updated": False, "reason": "launch_already_authorized_or_unavailable"}
        db.execute("UPDATE routes SET phase='launching',started_ms=? WHERE id=?", (now_ms(), route_id))
        owner = app_server_identity()
        if owner:
            db.execute("UPDATE routes SET owner_pid=?, owner_created_ms=? WHERE id=?", (*owner, route_id))
        event(db, route_id, "launching", "launch_authorized_once")
        return {"updated": True, "action": "spawn"}
    thread = request["thread"]
    if phase == "running" and thread == child:
        return {"updated": True, "phase": "running"}
    if phase != "launching" or not observe(thread, agent, parent, started, require_complete=False):
        return {"updated": False, "reason": "missing_native_start_evidence"}
    if db.execute("SELECT 1 FROM routes WHERE child=?", (thread,)).fetchone():
        return {"updated": False, "reason": "child_already_recorded"}
    db.execute("UPDATE routes SET phase='running',child=? WHERE id=?", (thread, route_id))
    event(db, route_id, "running", "native_start_observed")
    return {"updated": True, "phase": "running"}


def number(value, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError("invalid score or counter")
    return value


def choose(db, request, catalog, mode, root, allowed_agents):
    critical = request.get("critical") is True
    result = {"independent_audit": critical}
    if mode == "off":
        return {**result, "action": "manual", "reason": "disabled"}
    agent = request["agent"]
    if agent not in allowed_agents:
        raise ValueError("unknown agent")
    if request.get("blocked"):
        return {**result, "action": "blocked", "reason": "missing_prerequisite"}
    minimum = max(number(request["minimum_fit"], 1, 5), 4 if critical or request.get("audit_for") else 1)
    stage_label = request.get("dedup_key", request["stage"])
    if not IDENTIFIER.fullmatch(stage_label):
        raise ValueError("stage identifier required")
    key = bytes.fromhex(db.execute("SELECT secret FROM local_state").fetchone()[0])
    stage = hmac.new(key, f"{root}\n{stage_label}".encode(), hashlib.sha256).hexdigest()
    scope = hmac.new(key, root.encode(), hashlib.sha256).hexdigest()
    audit_for = request.get("audit_for")
    numeric_required = request.get("numeric_required") is True
    if not critical and db.execute("SELECT 1 FROM routes WHERE stage=? AND critical=1", (stage,)).fetchone():
        return {"action": "hold", "reason": "critical_required", "independent_audit": True}
    if audit_for is not None:
        target = db.execute("SELECT critical,status,scope,agent,numeric_required FROM routes WHERE id=?",
                            (audit_for,)).fetchone()
        if not target or target[:3] != (1, "pending", scope) or agent != "independent_auditor":
            raise ValueError("invalid independent audit linkage")
        numeric_required = bool(target[4]) or numeric_required
        if target[3] == agent or critical:
            raise ValueError("audit must be a distinct non-recursive role")
        audit = db.execute("""SELECT status FROM routes WHERE audit_for=?
                             AND status IN ('pending','verified') LIMIT 1""", (audit_for,)).fetchone()
        if audit:
            return {**result, "action": "hold", "reason": "audit_already_registered"}
    recent = db.execute(
        "SELECT model, effort, status FROM routes WHERE stage=? AND status!='cancelled' ORDER BY rowid",
        (stage,)).fetchall()
    if recent and recent[-1][2] in ("pending", "verified", "blocked", "unverified"):
        return {**result, "action": "hold", "reason": recent[-1][2]}
    if len(recent) >= 2 or (recent and request.get("retry_safe") is not True):
        return {**result, "action": "hold", "reason": "retry_budget_or_side_effects"}
    quota = catalog["quota_used_percent"]
    if quota is not None and quota >= 100:
        return {**result, "action": "hold", "reason": "subscription_window_exhausted"}
    local_fit = request.get("local_fit")
    if local_fit is not None:
        local_fit = number(local_fit, 1, 5)
    required = critical or audit_for or request.get("required") or request.get("override") is not None
    if local_fit is not None and local_fit >= minimum and not required:
        local_cost = number(request["local_cost"], 1, 5)
        handoff = number(request["handoff_cost"], 1, 5)
        candidates = request["candidates"]
        if not any(item["model"] in catalog["models"] and
                   item["effort"] in catalog["models"][item["model"]]["efforts"] and
                   number(item["fit"], 1, 5) >= local_fit and
                   (number(item["cost"], 1, 5) + handoff < local_cost or
                    (mode == "quality-first" and item["fit"] > local_fit)) for item in candidates):
            return {"action": "local", "reason": "handoff_exceeds_benefit"}
    active, awaiting = db.execute("""SELECT count(*),coalesce(sum(critical),0)
                                   FROM routes WHERE status='pending'""").fetchone()
    capacity = number(request.get("capacity", 4), 1, 4)
    if audit_for:
        capacity = 4
    elif quota is not None:
        capacity = min(capacity, 2 if quota >= 95 else 3 if quota >= 85 else 4)
    # A pending critical result occupies a reservation until its auditor finishes.
    # Reserve one slot under the hard cap, even when the caller can start four jobs.
    if active >= min(capacity, 3 if not audit_for and (critical or awaiting) else 4):
        return {**result, "action": "hold", "reason": "parallel_limit"}
    options = []
    override = request.get("override")
    if override is not None and not (
        isinstance(override, list) and len(override) == 2 and
        all(isinstance(value, str) for value in override)
    ):
        raise ValueError("invalid override")
    candidates = request["candidates"]
    if not isinstance(candidates, list) or len(candidates) > 24:
        raise ValueError("too many candidates")
    for candidate in candidates:
        model, effort = candidate["model"], candidate["effort"]
        fit = number(candidate["fit"], 1, 5)
        cost = number(candidate["cost"], 1, 5)
        if effort not in catalog["models"].get(model, {}).get("efforts", ()):
            continue
        if override is not None and [model, effort] != override:
            continue
        if fit < minimum:
            continue
        if recent:
            prior_model, prior_effort, failure = recent[-1]
            if model == prior_model and (
                failure == "model_unavailable" or EFFORTS.index(effort) <= EFFORTS.index(prior_effort)
            ):
                continue
            if failure == "reasoning_failed" and candidate.get("stronger_than_prior") is not True:
                continue
        count, passes = db.execute(
            """SELECT count(*), coalesce(sum(status='verified'),0) FROM routes
            WHERE agent=? AND actual_model=? AND actual_effort=? AND minimum_fit=?
            AND model=actual_model AND effort=actual_effort AND critical=?
            AND checked>0 AND evidence='runtime_record' AND evaluation=0
            AND status IN ('verified','reasoning_failed')""",
            (agent, model, effort, minimum, int(critical))).fetchone()
        history = (passes + 2) / (count + 4)
        calibration = 3 * (history - 0.5) if count >= 5 and not (critical or audit_for) else 0
        weight = 1 if mode == "quality-first" or critical or audit_for else 6 if mode == "economy" else 2
        if quota is not None and quota >= 85 and not (critical or audit_for) and mode != "quality-first":
            weight += 2
        score = 5 * fit - weight * cost + calibration
        options.append((score, fit, -cost, model, effort))
    if not options:
        return {**result, "action": "manual", "reason": "no_valid_candidate"}
    _, _, _, model, effort = max(options)
    reason = (
        "manual_override" if override is not None else recent[-1][2] if recent else
        "critical_quality" if critical or audit_for else "quota_pressure" if quota is not None and quota >= 85 else "stage_fit"
    )
    parent = request.get("parent") or os.getenv("CODEX_THREAD_ID")
    try:
        valid_parent = bool(parent and str(uuid.UUID(parent)) == parent)
    except (ValueError, AttributeError, TypeError):
        valid_parent = False
    if not valid_parent:
        return {**result, "action": "manual", "reason": "parent_required"}
    if audit_for and db.execute("SELECT expected_parent FROM routes WHERE id=?", (audit_for,)).fetchone()[0] != parent:
        return {**result, "action": "hold", "reason": "audit_parent_mismatch"}
    route_id = str(uuid.uuid4())
    db.execute(
        """INSERT INTO routes(id,stage,agent,model,effort,reason,mode,status,stamp,minimum_fit,
        critical,audit_for,scope,started_ms,expected_parent,quota_before,evaluation,numeric_required)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (route_id, stage, agent, model, effort, reason, mode, "pending", int(time.time()), minimum,
         int(critical), audit_for, scope, time.time_ns() // 1_000_000, parent, quota,
         int(request.get("evaluation") is True), int(numeric_required)))
    deadline = now_ms() + RESERVATION_MS
    db.execute("UPDATE routes SET phase='reserved',expires_ms=? WHERE id=?", (deadline, route_id))
    event(db, route_id, "reserved", "awaiting_launch_authorization")
    return {"action": "reserved", "expires_ms": deadline, "parent": parent, "id": route_id, "agent_type": agent, "model": model,
            "reasoning_effort": effort, "reason": reason, "independent_audit": critical}


def observe(thread, expected_role, parent, reserved_ms=None, *, require_complete=True, allow_aborted=False):
    if str(uuid.UUID(thread)) != thread or not parent:
        raise ValueError("invalid native thread")
    sessions = BASE.parent / "sessions"
    for path in sessions.glob(f"*/*/*/rollout-*-{thread}.jsonl"):
        observed = {}
        with path.open(encoding="utf-8") as stream:
            matched = False
            for line in stream:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                data = event.get("payload") or {}
                if event["type"] == "session_meta":
                    source = data.get("source")
                    spawn = source.get("subagent", {}).get("thread_spawn", {}) if isinstance(source, dict) else {}
                    if (data.get("id") != thread or data.get("agent_role") != expected_role or
                            spawn.get("parent_thread_id") != parent):
                        return {}
                    if reserved_ms is not None:
                        created = datetime.fromisoformat(data["timestamp"]).timestamp() * 1000
                        if int(created) < reserved_ms:
                            return {}
                    matched = True
                elif not matched:
                    continue
                elif event["type"] == "event_msg" and data.get("type") == "task_started":
                    observed["completed"] = observed["aborted"] = False
                elif event["type"] == "turn_context":
                    observed["completed"] = False
                    observed["aborted"] = False
                    current = {"actual_model": data.get("model"), "actual_effort": data.get("effort"),
                               "evidence": "runtime_record"}
                    if "actual_model" in observed and any(observed[k] != current[k] for k in current):
                        return {}
                    observed.update(current)
                elif data.get("type") == "token_count":
                    usage = (data.get("info") or {}).get("total_token_usage") or {}
                    if usage:
                        observed.update(cached_input_tokens=usage.get("cached_input_tokens"),
                                        input_tokens=usage.get("input_tokens"),
                                        output_tokens=usage.get("output_tokens"),
                                        reasoning_tokens=usage.get("reasoning_output_tokens"))
                elif event["type"] == "event_msg" and data.get("type") == "task_complete":
                    observed["completed"] = not data.get("error")
                    observed["aborted"] = bool(data.get("error"))
                elif event["type"] == "event_msg" and data.get("type") == "turn_aborted":
                    observed["completed"] = False
                    observed["aborted"] = True
                elif data.get("type") == "model_reroute":
                    return {}
        return observed if (observed.get("completed") or (allow_aborted and observed.get("aborted")) or not require_complete) and observed.get("evidence") and observed.get("actual_model") and observed.get("actual_effort") else {}
    return {}


def numeric_checks(checks):
    if not isinstance(checks, list) or len(checks) > 16:
        raise ValueError("invalid checks")
    passed = 0
    for item in checks:
        values = [item[key] for key in ("expected", "actual", "tolerance")]
        if any(type(value) not in (int, float) or not abs(value) <= 10**30 for value in values):
            raise ValueError("invalid numeric check")
        expected, actual, tolerance = (Decimal(str(value)) for value in values)
        if tolerance < 0:
            raise ValueError("negative tolerance")
        passed += abs(expected - actual) <= tolerance
    return len(checks), passed


def finish(db, request):
    status = request["status"]
    if status not in OUTCOMES:
        raise ValueError("invalid outcome")
    pending = db.execute(
        "SELECT agent,critical,started_ms,expected_parent,audit_for,model,effort,numeric_required FROM routes WHERE id=? AND status='pending'",
        (request["id"],)).fetchone()
    if not pending:
        return {"updated": False}
    agent, critical, started_ms, expected_parent, audit_for, model, effort, numeric_required = pending
    checked, passed = numeric_checks(request.get("checks", []))
    if status == "verified" and numeric_required and not checked:
        return {"updated": False, "reason": "numeric_checks_required"}
    if status == "verified" and checked != passed:
        status = "reasoning_failed"
    if status == "reasoning_failed" and checked and checked == passed:
        raise ValueError("passing checks do not establish reasoning failure")
    phase, bound_child = db.execute("SELECT phase,child FROM routes WHERE id=?", (request["id"],)).fetchone()
    thread = request.get("thread") or bound_child
    if phase == "reserved" or (bound_child and bound_child != thread):
        return {"updated": False, "reason": "route_not_launched_or_child_mismatch"}
    observed = {}
    if thread:
        parent = request.get("parent") or os.getenv("CODEX_THREAD_ID")
        if expected_parent and parent != expected_parent:
            raise ValueError("unexpected parent thread")
        if db.execute("SELECT 1 FROM routes WHERE child=? AND id<>?", (thread, request["id"])).fetchone():
            return {"updated": False, "reason": "child_already_recorded"}
        observed = observe(thread, agent, parent, started_ms, allow_aborted=status == "cancelled") if parent else {}
    if phase in ("launching", "running") and not observed:
        return {"updated": False, "reason": "missing_child_evidence", "independent_audit": bool(critical)}
    if phase == "legacy" and (not observed or not expected_parent):
        return {"updated": False, "reason": "legacy_requires_evidence_or_administrative_release"}
    if (critical or audit_for) and status == "verified" and not observed:
        return {"updated": False, "reason": "missing_child_evidence", "independent_audit": bool(critical)}
    if (critical or audit_for) and status == "verified" and (
        observed.get("actual_model"), observed.get("actual_effort")
    ) != (model, effort):
        return {"updated": False, "reason": "route_runtime_mismatch"}
    if critical and status == "verified":
        complete = db.execute(
            """SELECT 1 FROM routes WHERE audit_for=? AND status='verified'
               AND evidence='runtime_record' AND child IS NOT NULL AND child<>? LIMIT 1""", (request["id"], thread)).fetchone()
        if not complete:
            return {"updated": False, "reason": "independent_audit_required", "independent_audit": True}
    actual_model = observed.get("actual_model")
    actual_effort = observed.get("actual_effort")
    evidence = observed.get("evidence")
    if actual_model is not None and not IDENTIFIER.fullmatch(actual_model):
        raise ValueError("invalid observed model")
    if actual_effort is not None and actual_effort not in (*EFFORTS, "none", "ultra", "persistent"):
        raise ValueError("invalid observed effort")
    if (actual_model or actual_effort) and not evidence:
        raise ValueError("observed parameters require evidence")
    usage = [observed.get(key) for key in ("input_tokens", "output_tokens", "reasoning_tokens", "cached_input_tokens")]
    for value in usage:
        if value is not None:
            number(value, 0, 10**12)
    if usage[3] is not None and (usage[0] is None or usage[3] > usage[0]):
        raise ValueError("invalid cached usage")
    cursor = db.execute(
        """UPDATE routes SET status=?,actual_model=?,actual_effort=?,evidence=?,
        input_tokens=?,output_tokens=?,reasoning_tokens=?,cached_input_tokens=?,checked=?,passed=?,child=?,elapsed_ms=?
        WHERE id=? AND status='pending'""",
        (status, actual_model, actual_effort, evidence, *usage, checked, passed, thread if observed else None,
         time.time_ns() // 1_000_000 - started_ms if started_ms else None, request["id"]))
    if cursor.rowcount:
        db.execute("UPDATE routes SET phase='finished' WHERE id=?", (request["id"],))
        event(db, request["id"], status,
              "native_abort_observed" if observed.get("aborted") else "native_completion_observed")
    return {"updated": cursor.rowcount == 1, "status": status, "checked": checked, "passed": passed,
            "runtime_observed": bool(observed)}


def execute(command, request, *, response_compact=False):
    settings = BASE / "mode.json"
    mode = json.loads(settings.read_text(encoding="utf-8")) if settings.exists() else "adaptive"
    if not isinstance(request, dict):
        raise ValueError("request must be an object")
    if command == "inventory":
        if mode == "off":
            return {"mode": mode}
        result = inventory(refresh=request.get("refresh") is True)
        if response_compact and not request.get("details"):
            result = {**result, "models": {name: {k: v for k, v in info.items() if k != "description"}
                                           for name, info in result["models"].items()}}
        return {"mode": mode, **result}
    batch = command in ("route_batch", "finish_batch")
    operation = command.removesuffix("_batch")
    items = request["items"] if batch else [request]
    if batch and (not isinstance(items, list) or not 1 <= len(items) <= 8 or
                  any(not isinstance(item, dict) for item in items)):
        raise ValueError("invalid batch")
    catalog = {}
    if operation == "route" and mode != "off" and any(not item.get("blocked") for item in items):
        try:
            catalog = inventory(refresh=any(item.get("refresh") is True for item in items))
        except CONNECTION_ERRORS:
            results = [{"action": "manual", "reason": "local_or_service_unavailable",
                        "independent_audit": bool(item.get("critical"))} for item in items]
            return results if batch else results[0]
    allowed = {file.stem for file in (BASE.parent / "agents").glob("*.toml")}
    root = str(Path.cwd().resolve()).casefold()
    with closing(sqlite3.connect(BASE / "routes.sqlite3", timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        init(db)
        expire_reservations(db)
        if operation in ("route", "slots", "status"):
            reconcile(db)
        if operation in ("authorize_launch", "confirm_launch", "release_lost"):
            return lifecycle(db, operation, request)
        if operation == "slots":
            db.row_factory = sqlite3.Row
            return {"pending": [dict(row) for row in db.execute(
                """SELECT id,agent,phase,expected_parent,child,expires_ms,stamp,critical,audit_for, CASE phase
                WHEN 'legacy' THEN 'missing_legacy_binding'
                WHEN 'reserved' THEN 'awaiting_launch_authorization'
                WHEN 'launching' THEN 'awaiting_native_start_or_reconciliation'
                WHEN 'running' THEN 'awaiting_native_completion_or_audit'
                END AS slot_reason FROM routes WHERE status='pending'""")],
                "history": [dict(row) for row in db.execute("SELECT * FROM route_events ORDER BY seq DESC LIMIT 50")]}
        if operation == "route":
            results = [choose(db, item, catalog, mode, root, allowed) for item in items]
        elif operation == "finish":
            results = [finish(db, item) for item in items]
        elif operation == "report":
            from telemetry import report
            return report(db, request)
        elif operation == "record_root":
            from telemetry import record_root
            return record_root(db, request, BASE.parent / "sessions")
        elif operation == "status":
            db.row_factory = sqlite3.Row
            return {"mode": mode, "routes": [dict(row) for row in db.execute(
                "SELECT id,agent,model,effort,reason,mode,status,stamp,actual_model,actual_effort,"
                "evidence,input_tokens,cached_input_tokens,output_tokens,reasoning_tokens,checked,passed,"
                "child,elapsed_ms,quota_before,critical,audit_for,evaluation "
                "FROM routes ORDER BY rowid DESC LIMIT 50")]}
        else:
            raise ValueError("unknown command")
    return results if batch else results[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("inventory", "route", "finish", "route_batch",
                        "finish_batch", "record_root", "report", "mode", "status",
                        "authorize_launch", "confirm_launch", "release_lost", "slots"))
    parser.add_argument("value", nargs="?")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    settings = BASE / "mode.json"
    mode = json.loads(settings.read_text(encoding="utf-8")) if settings.exists() else "adaptive"
    if args.command == "mode":
        if args.value is not None:
            if args.value not in MODES:
                parser.error("mode must be economy, adaptive, quality-first or off")
            temp = settings.with_name(uuid.uuid4().hex)
            temp.write_text(json.dumps(args.value), encoding="utf-8")
            os.replace(temp, settings)
            mode = args.value
        result = {"mode": mode}
    else:
        raw = sys.stdin.read() if args.command not in ("status", "inventory") else ""
        request = json.loads(raw) if raw.strip() else {}
        if args.command == "inventory" and args.refresh:
            request["refresh"] = True
        result = execute(args.command, request)
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    try:
        main()
    except CONNECTION_ERRORS:
        print(json.dumps({"action": "manual", "reason": "local_or_service_unavailable"}))
        sys.exit(2)
    except (ValueError, KeyError, TypeError, sqlite3.Error):
        print(json.dumps({"action": "manual", "reason": "invalid_input_or_journal_error"}))
        sys.exit(2)
