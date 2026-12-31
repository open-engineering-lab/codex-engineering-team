"""Reversible extraction of the identical MCP section from engineering profiles."""
import json
import re
import tomllib

SECTION = re.compile(r"(?ms)^## MCP и локальные приложения\n.*?(?=^#{1,3} |\Z)")
ROLES = (
    "autocad_engineer bridge_loads_engineer chief_engineer engineering_developer "
    "excel_engineer geotechnical_engineer independent_auditor numerical_modeling_engineer "
    "project_configuration_manager robur_engineer standards_expert steel_connections_engineer "
    "structural_engineer team_lead technical_writer"
).split()
POINTER = ("## MCP и локальные приложения\n\n"
           "Перед первым применением MCP или локального приложения прочти "
           "`resource-optimizer/state/guides/profile-mcp.md` из CODEX_HOME "
           "(по умолчанию ~/.codex). Соблюдай ограничения разрешений и приложений.\n\n")

def encoded(value):
    return json.dumps(value, ensure_ascii=False)[1:-1].encode("utf-8")

def plan(home, state, enable):
    guide = state / "guides/profile-mcp.md"
    if not enable and not guide.exists():
        return [], None
    if not (home / "agents").is_dir():
        return [], None
    common = guide.read_text(encoding="utf-8") if guide.is_file() else None
    edits = []
    for role in ROLES:
        path = home / "agents" / (role + ".toml")
        blob = path.read_bytes()
        doc = tomllib.loads(blob.decode("utf-8-sig"))
        if doc.get("name") != role or {"model", "model_reasoning_effort"} & doc.keys():
            raise ValueError(f"Unexpected profile configuration: {role}")
        instr = doc["developer_instructions"]
        if common is None:
            match = SECTION.search(instr)
            if not match or match[0] == POINTER:
                raise ValueError(f"Missing original MCP instructions: {role}")
            common = match[0]
        before, after = (common, POINTER) if enable else (POINTER, common)
        if instr.count(after) == 1 and before not in instr:
            continue
        if instr.count(before) != 1 or after in instr or blob.count(encoded(before)) != 1:
            raise ValueError(f"Profile edit conflict: {role}")
        changed = blob.replace(encoded(before), encoded(after), 1)
        expected = dict(doc, developer_instructions=instr.replace(before, after, 1))
        if tomllib.loads(changed.decode("utf-8-sig")) != expected:
            raise ValueError(f"Profile validation failed: {role}")
        edits.append((path, blob, changed))
    return edits, common
