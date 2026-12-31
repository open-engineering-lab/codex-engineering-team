"""Timestamped local usage ledger. Stores counters and coverage, never message bodies."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import sqlite3

FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")

def stamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("missing timezone")
    return dt.timestamp()

def counts(value):
    values = tuple(value.get(k) for k in FIELDS)
    if any(n is not None and (type(n) is not int or not 0 <= n <= 10**12) for n in values):
        raise ValueError("invalid counters")
    if values[1] is not None and (values[0] is None or values[1] > values[0]):
        raise ValueError("invalid cache counters")
    return values

def delta(before, total, last):
    if before is None:
        if last is None:
            return (None,) * 4, "baseline-only"
        return last, "first-observed"
    if total == before:
        return None, None
    if any(a is not None and b is not None and b < a for a, b in zip(before, total)):
        return last or (None,) * 4, "reset"
    values = tuple(b-a if a is not None and b is not None else None for a, b in zip(before, total))
    if values[1] is not None and (values[0] is None or values[1] > values[0]):
        return last or (None,) * 4, "counter-change"
    if last is not None and any(a is not None and b is not None and a != b for a, b in zip(values, last)):
        return last, "gap"
    return values, "delta"

def open_ledger(state):
    db = sqlite3.connect(state / "telemetry.sqlite3", timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS cursor_v2(
          thread TEXT PRIMARY KEY, identity TEXT, offset INTEGER, stamp INTEGER,
          kind TEXT, parent TEXT, counters TEXT, model TEXT, effort TEXT, start REAL);
        CREATE TABLE IF NOT EXISTS events_v2(
          thread TEXT, event TEXT, stamp REAL, kind TEXT, stream TEXT, model TEXT, effort TEXT,
          i INTEGER, c INTEGER, o INTEGER, r INTEGER, duration INTEGER, quality TEXT,
          PRIMARY KEY(thread,event));
        CREATE INDEX IF NOT EXISTS events_v2_stamp ON events_v2(stamp);
        CREATE TABLE IF NOT EXISTS pending_v2(
          thread TEXT PRIMARY KEY, attempts INTEGER, next_try REAL, status TEXT);
    """)
    return db

def scan(db, path, thread, now):
    st = path.stat()
    identity = f"{st.st_dev}:{st.st_ino}"
    row = db.execute("SELECT identity,offset,stamp,kind,parent,counters,model,effort,start FROM cursor_v2 WHERE thread=?", (thread,)).fetchone()
    offset = 0
    kind = parent = prior = model = effort = start = None
    if row and row[0] == identity and row[1] <= st.st_size:
        _, offset, changed, kind, parent, prior, model, effort, start = row
        if changed == st.st_mtime_ns:
            return False, 0
        prior = json.loads(prior) if prior else None
        prior = tuple(prior) if prior else None
    bad = 0
    with path.open("rb") as stream:
        stream.seek(offset)
        while line := stream.readline():
            if not line.endswith(b"\n"):
                break
            offset = stream.tell()
            try:
                evt = json.loads(line)
                category, p = evt["type"], evt.get("payload") or {}
                code = p.get("type")
                if category == "session_meta" and p.get("id") == thread:
                    source = p.get("source")
                    parent = p.get("parent_thread_id")
                    kind = "child" if parent or p.get("agent_role") or isinstance(source, dict) and "subagent" in source else "root"
                if not kind:
                    continue
                if category == "turn_context":
                    model, effort = p.get("model"), p.get("effort")
                if category == "event_msg" and code == "task_complete" and kind == "root":
                    db.execute("INSERT OR REPLACE INTO pending_v2 VALUES (?,0,?,'pending')", (thread, now))
                if category == "event_msg" and code == "task_started" and evt.get("timestamp"):
                    start = stamp(evt["timestamp"])
                values, quality, duration = (None,) * 4, None, None
                if category == "event_msg" and code == "token_count" and p.get("info"):
                    info = p["info"]
                    total = counts(info["total_token_usage"])
                    last = counts(info["last_token_usage"]) if info.get("last_token_usage") else None
                    values, quality = delta(prior, total, last)
                    if values is None:
                        continue
                    event_kind = "usage"
                elif category == "response_item" and code in {"function_call", "custom_tool_call"} and p.get("call_id"):
                    event_kind = "tool"
                elif category == "event_msg" and code == "task_complete" and evt.get("timestamp"):
                    event_kind = "complete"
                    duration = p.get("duration_ms")
                    if duration is None and start is not None:
                        duration = max(0, round((stamp(evt["timestamp"])-start)*1000))
                else:
                    continue
                timestamp = stamp(evt["timestamp"])
                event_id = ("tool:" + p["call_id"] if event_kind == "tool" else hashlib.sha256(line).hexdigest())
                db.execute("INSERT OR IGNORE INTO events_v2 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (thread,event_id,timestamp,event_kind,kind,model,effort,*values,duration,quality))
                if event_kind == "usage":
                    prior = total
            except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
                bad += 1
    db.execute("INSERT OR REPLACE INTO cursor_v2 VALUES (?,?,?,?,?,?,?,?,?,?)",
               (thread,identity,offset,st.st_mtime_ns,kind,parent,json.dumps(prior),model,effort,start))
    return True, bad

def summary(state, begin, end):
    if not (state / "telemetry.sqlite3").is_file():
        return []
    with closing(open_ledger(state)) as db:
        cursor = db.execute("""
            SELECT stream,COALESCE(model,'unknown') model,COALESCE(effort,'unknown') effort,
                   COUNT(DISTINCT thread) threads,
                   SUM(kind='usage') usage_events,SUM(kind='tool') tool_calls,
                   SUM(kind='complete') completed,SUM(duration) duration_ms,
                   SUM(i) input_tokens,COUNT(i) input_observed,
                   SUM(c) cached_input_tokens,COUNT(c) cached_observed,
                   SUM(i-c) uncached_input_tokens,COUNT(i-c) uncached_observed,
                   SUM(o) output_tokens,SUM(r) reasoning_tokens,
                   SUM(quality IN ('baseline-only','gap','reset','counter-change')) discontinuities
            FROM events_v2 WHERE stamp>=? AND stamp<? GROUP BY 1,2,3 ORDER BY 1,2,3
        """, (begin,end))
        names = [col[0] for col in cursor.description]
        return [dict(zip(names,row)) for row in cursor]
