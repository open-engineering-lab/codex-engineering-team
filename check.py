"""Offline checks. No changes to Codex home."""
from pathlib import Path
import ast, hashlib, json, tomllib, tempfile, subprocess, sys

root = Path(__file__).resolve().parent
def check(ok, label):
    if not ok:
        raise ValueError(label)

roles = list((root / ".codex/agents").glob("*.toml"))
skills = list((root / ".agents/skills").glob("*/SKILL.md"))
check(len(roles) == 15 and len(skills) == 10, "Unexpected role or skill count")
for file in roles:
    role = tomllib.loads(file.read_text(encoding="utf-8"))
    source = root / "plugins/engineering-team/skills" / file.stem.replace("_","-") / "SKILL.md"
    body = source.read_text(encoding="utf-8-sig").split("---",2)[2].strip()
    check(role["name"] == file.stem and role["developer_instructions"] == body.replace("references/","plugins/engineering-team/references/"), file)
for folder, key in [("adaptive-engineering-router","sha256"), ("resource-optimizer","files")]:
    base = root / folder
    for name, expected in json.loads((base/"manifest.json").read_bytes())[key].items():
        check(hashlib.sha256((base/name).read_bytes()).hexdigest() == expected, name)
for folder in ("adaptive-engineering-router","engineering-workspace","engineering-research-toolkit","resource-optimizer"):
    for file in (root/folder).rglob("*.py"):
        ast.parse(file.read_text(encoding="utf-8-sig"))
with tempfile.TemporaryDirectory() as demo:
    for args in (["init",demo,"--name","Demo"],["check",demo]):
        result = subprocess.run([sys.executable,"-B","-X","utf8",str(root/"engineering-workspace/ew.py"),*args],capture_output=True,encoding="utf-8")
        if args[0] == "check" and result.returncode == 1 and "REVIEW:" in result.stdout and "OK" in result.stdout:
            print(result.stdout.strip())
        else:
            result.check_returncode()
print("OK: 15 roles, 10 skills, two manifests, Python syntax and temporary workspace.")
