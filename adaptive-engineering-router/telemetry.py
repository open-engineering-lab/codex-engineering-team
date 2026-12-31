"""Read-only aggregation and explicit capture of completed root-thread usage."""
from datetime import datetime, timezone
import json
import uuid


USAGE = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens")


def period_value(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("period requires timezone")
    return dt.timestamp()


def record_root(db, request, sessions):
    thread = request["thread"]
    if str(uuid.UUID(thread)) != thread:
        raise ValueError("invalid root thread")
    for path in sessions.glob(f"*/*/*/rollout-*-{thread}.jsonl"):
        usage = started = completed = None
        matched = False
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                payload = event.get("payload") or {}
                if event.get("type") == "session_meta":
                    source = payload.get("source")
                    if payload.get("id") != thread or payload.get("agent_role") or (
                        isinstance(source, dict) and "subagent" in source
                    ):
                        raise ValueError("not a root thread")
                    matched = True
                if not matched or event.get("type") != "event_msg":
                    continue
                kind = payload.get("type")
                if kind == "task_started":
                    started = started or period_value(event["timestamp"])
                    completed = None
                elif kind == "task_complete":
                    completed = period_value(event["timestamp"])
                elif kind == "token_count" and payload.get("info"):
                    usage = payload["info"]["total_token_usage"]
        if not (matched and usage and started is not None and completed is not None):
            break
        values = [usage.get("reasoning_output_tokens" if key == "reasoning_tokens" else key)
                  for key in USAGE]
        if any(value is not None and (type(value) is not int or not 0 <= value <= 10**12)
               for value in values):
            raise ValueError("invalid usage")
        if values[1] is not None and (values[0] is None or values[1] > values[0]):
            raise ValueError("invalid cached usage")
        db.execute("""INSERT INTO root_usage VALUES(?,?,?,?,?,?,?)
                     ON CONFLICT(thread) DO UPDATE SET stamp=excluded.stamp,
                     input_tokens=excluded.input_tokens,cached_input_tokens=excluded.cached_input_tokens,
                     output_tokens=excluded.output_tokens,reasoning_tokens=excluded.reasoning_tokens,
                     elapsed_ms=excluded.elapsed_ms WHERE excluded.stamp>=root_usage.stamp""",
                   (thread, completed, *values, round((completed-started)*1000)))
        return {"recorded": True}
    return {"recorded": False, "reason": "missing_completed_root_log"}


def report(db, request):
    now = datetime.now(timezone.utc).isoformat()
    end = period_value(request.get("until", now))
    start = period_value(request["since"]) if "since" in request else end-86400*30
    if not start < end:
        raise ValueError("empty or inverted period")
    fields = (*USAGE, "elapsed_ms")
    totals = ",".join(f"SUM({column}),COUNT({column})" for column in fields)
    totals += ",SUM(input_tokens-cached_input_tokens),COUNT(input_tokens-cached_input_tokens)"
    params = (start,end)

    def decode(values):
        return {key: {"total": total, "observed": count}
                for key,total,count in zip((*fields,"uncached_input_tokens"),values[::2],values[1::2])}

    where = "stamp>=? AND stamp<?"
    if not request.get("include_evaluation"):
        where += " AND coalesce(evaluation,0)=0"
    routes = {
        status: {"count": count, "checked": checked, "passed": passed, **decode(sums)}
        for status,count,checked,passed,*sums in db.execute(
            f"SELECT status,COUNT(*),SUM(checked),SUM(passed),{totals} FROM routes "
            f"WHERE {where} GROUP BY status ORDER BY status",params)
    }
    count,*sums=db.execute(
        f"SELECT COUNT(*),{totals} FROM root_usage WHERE stamp>=? AND stamp<?", params).fetchone()
    return {"since": datetime.fromtimestamp(start,timezone.utc).isoformat(),
            "until": datetime.fromtimestamp(end,timezone.utc).isoformat(),
            "routes_by_reservation":routes,"roots_by_completion":{"count":count,**decode(sums)}}
