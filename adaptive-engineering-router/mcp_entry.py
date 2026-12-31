"""Bounded local MCP entry point for the same router and journal."""
import json
from pathlib import Path
import sqlite3
import router
import sys


SCHEMAS = {
    "inventory": {"type": "object", "additionalProperties": False, "properties": {
        "refresh": {"type": "boolean"}, "details": {"type": "boolean"},
    }},
    "route": {
        "type": "object",
        "properties": {
            "agent": {"type": "string"}, "stage": {"type": "string"},
            "minimum_fit": {"type": "integer"}, "critical": {"type": "boolean"},
            "blocked": {"type": "boolean"}, "retry_safe": {"type": "boolean"},
            "dedup_key": {"type": "string"}, "audit_for": {"type": "string"},
            "parent": {"type": "string"},
            "evaluation": {"type": "boolean"},
            "refresh": {"type": "boolean"},
            **dict.fromkeys(("local_fit", "local_cost", "handoff_cost", "capacity"), {"type": "integer"}),
            "required": {"type": "boolean"}, "numeric_required": {"type": "boolean"},
            "override": {"type": "array", "items": {"type": "string"}},
            "candidates": {"type": "array", "maxItems": 24, "items": {
                "type": "object",
                "properties": {
                    "model": {"type": "string"}, "effort": {"type": "string"},
                    "fit": {"type": "integer"}, "cost": {"type": "integer"},
                    "stronger_than_prior": {"type": "boolean"},
                },
                "required": ["model", "effort", "fit", "cost"],
                "additionalProperties": False,
            }},
        },
        "required": ["agent", "stage", "minimum_fit", "candidates"],
        "additionalProperties": False,
    },
    "finish": {
        "type": "object",
        "properties": {
            **dict.fromkeys(("id", "status", "thread", "parent"), {"type": "string"}),
            "checks": {"type": "array", "maxItems": 16, "items": {
                "type": "object",
                "properties": dict.fromkeys(("expected", "actual", "tolerance"), {"type": "number"}),
                "required": ["expected", "actual", "tolerance"], "additionalProperties": False,
            }},
        },
        "required": ["id", "status"],
        "additionalProperties": False,
    },
}
for name, fields in (("authorize_launch", ("id", "parent")),
                     ("confirm_launch", ("id", "parent", "thread")), ("slots", ())):
    SCHEMAS[name] = {"type": "object", "properties": dict.fromkeys(fields, {"type": "string"}),
                     "required": list(fields), "additionalProperties": False}

for name in ("route", "finish"):
    SCHEMAS[name + "_batch"] = {
        "type": "object", "required": ["items"], "additionalProperties": False,
        "properties": {"items": {"type": "array", "minItems": 1, "maxItems": 8,
                                 "items": {"type": "object"}}},
    }

DESCRIPTIONS = {
    "authorize_launch": "Authorize exactly one native launch for an unexpired reservation.",
    "confirm_launch": "Bind a native child using its runtime record.",
    "slots": "Show pending phases and recent lifecycle history.",
    "inventory": "Models, mode and quota.",
    "route": "Reserve one route.",
    "finish": "Record a checked outcome.",
    "route_batch": "Reserve routes in order. items use route arguments.",
    "finish_batch": "Record outcomes in order. items use finish arguments.",
}


def dispatch(message):
    method = message.get("method")
    params = message.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError("invalid params")
    if method == "initialize":
        requested = params.get("protocolVersion")
        supported = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
        return {"protocolVersion": requested if requested in supported else supported[-1],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "adaptive-engineering-router", "version": Path(__file__).with_name("VERSION").read_text().strip()}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [
            {
                "name": name, "description": DESCRIPTIONS[name], "inputSchema": schema,
                "annotations": {
                    "readOnlyHint": name == "inventory", "destructiveHint": False,
                    "idempotentHint": name == "inventory", "openWorldHint": not name.startswith("finish"),
                },
            }
            for name, schema in SCHEMAS.items()
        ]}
    if method != "tools/call" or params.get("name") not in SCHEMAS:
        raise KeyError("Unsupported method or tool")
    arguments = params.get("arguments", {})
    if not isinstance(arguments, dict):
        raise ValueError("invalid arguments")
    body = json.dumps(arguments)
    if len(body) > 16000:
        raise ValueError("Request exceeds limit")
    tool = params["name"]
    base = tool.removesuffix("_batch")
    if tool != base:
        items = arguments.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 8:
            raise ValueError("invalid batch")
    else:
        items = [arguments]
    for item in items:
        schema = SCHEMAS[base]
        if not isinstance(item, dict) or set(item) - schema["properties"].keys() or \
                not set(schema.get("required", ())).issubset(item):
            raise ValueError("invalid arguments")
    try:
        result = router.execute(tool, arguments, response_compact=True)
    except router.CONNECTION_ERRORS:
        result = {"action": "manual", "reason": "local_or_service_unavailable"}
        error = True
    else:
        error = False
    return {"content": [{"type": "text", "text": json.dumps(result, separators=(",", ":"))}],
            "isError": error}


def main():
    for line in sys.stdin.buffer:
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or "id" not in request:
                continue
        except ValueError:
            continue
        response = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            response["result"] = dispatch(request)
        except KeyError:
            response["error"] = {"code": -32601, "message": "Unsupported method or tool"}
        except (ValueError, TypeError):
            response["error"] = {"code": -32602, "message": "Invalid arguments"}
        except (OSError, sqlite3.Error):
            response["error"] = {"code": -32603, "message": "Local router unavailable"}
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()
