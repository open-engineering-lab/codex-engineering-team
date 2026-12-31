"""Copy a local project from this release. No package or profile installation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat

ROOT = Path(__file__).resolve().parent
RECEIPT = ".codex-engineering-team.json"


def inventory():
    """Keep runtime state, credentials and untracked scripts out of the copy."""
    yield from ("install.py", "doctor.py", "setup_gui.py", "benchmark.py", "select_format.py",
                "examples/excel_review.py", "examples/excel_review.md", "examples/beam.html", "examples/structures.py", "examples/structures.md", "AGENTS.md", "LICENSE", "check.py", "requirements-optional.txt",
                ".agents/plugins/marketplace.json", "plugins/engineering-team/plugin.json")
    for name in ("examples/README.md", "examples/demo.py"):
        if (ROOT / name).exists():
            yield name
    for skill in """
        bridge-inspection cfrp-hybrid-structures creep-shrinkage-temperature
        engineering-excel engineering-scientific-research fatigue-cold-resistance
        fem-verification high-strength-bolted-connections steel-concrete-composite-bridges
        structural-optimization
    """.split():
        yield f".agents/skills/{skill}/SKILL.md"
    plugin = "plugins/engineering-team"
    for role in """
        autocad_engineer bridge_loads_engineer chief_engineer engineering_developer
        excel_engineer geotechnical_engineer independent_auditor numerical_modeling_engineer
        project_configuration_manager robur_engineer standards_expert steel_connections_engineer
        structural_engineer team_lead technical_writer
    """.split():
        yield f".codex/agents/{role}.toml"
        base = f"{plugin}/skills/{role.replace('_', '-')}"
        yield f"{base}/SKILL.md"
        for ref in ("handoff.md", "memory-log.md", "team-rules.md"):
            yield f"{base}/references/{ref}"
    for ref in ("handoff.md", "memory-log.md", "team-rules.md"):
        yield f"{plugin}/references/{ref}"
    modules = {
        "adaptive-engineering-router": """
            app_server.py install.py manifest.json mcp_entry.py RECOVERY.md route-guide.md
            router.py SHA256SUMS telemetry.py test_lifecycle.py test_resolution.py VERSION""",
        "engineering-research-toolkit": """
            example_card.json README.md research.py storage.py test_final_workflow.py
            test_research.py test_toolkit.py toolkit.py""",
        "engineering-workspace": """
            cad_audit.py calculation_cache.py dependencies.py engineering_calculations.py
            ew.py handoff.py memory.py model_types.py readiness.py standards_catalog.py
            sync_audit.py template_catalog.py workbook_audit.py templates/project.json
            operations/engops.py operations/QUICK_COMMANDS.md operations/README.md
            operations/templates/release.json operations/templates/sync.json
            operations/templates/task.md operations/tests/test_engops.py""",
        "resource-optimizer": """
            context-guide.md ledger.py local_ops.py manifest.json metrics.py optimizer.py
            practical.py profiles.py README.md test_final.py test_local_ops.py test_metrics.py
            test_optimizer.py VERSION state/guides/excel.md state/guides/nanocad.md
            state/guides/profile-mcp.md state/guides/roles.md state/guides/windows.md""",
    }
    for folder, files in modules.items():
        for name in files.split():
            yield f"{folder}/{name}"


def reject_link(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Link or reparse point: {path}")


def read_file(base, name):
    path = base
    for part in Path(name).parts:
        path /= part
        reject_link(path)
    if not path.is_file():
        raise ValueError(f"Expected regular file: {path}")
    return path.read_bytes()


def run(action, target, dry_run):
    destination = Path(os.path.abspath(target))
    for entry in (*reversed(destination.parents), destination):
        if os.path.lexists(entry):
            reject_link(entry)
    if not destination.parent.is_dir():
        raise ValueError("Target parent must exist")
    home = Path.home()
    for protected in (ROOT, home / ".codex", home / ".agents",
                      Path(os.environ.get("CODEX_HOME") or home / ".codex")):
        if destination.resolve().is_relative_to(protected.resolve()):
            raise ValueError(f"Protected directory: {protected}")
    data = {name: read_file(ROOT, name) for name in inventory()}
    hashes = {name: hashlib.sha256(content).hexdigest() for name, content in data.items()}
    data[RECEIPT] = json.dumps(hashes, sort_keys=True, indent=2).encode()
    if action == "install":
        if destination.exists() and any(destination.iterdir()):
            raise ValueError("Target must be empty")
        if not dry_run:
            destination.mkdir(exist_ok=True)
            for name, content in data.items():
                path = destination / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as output:
                    output.write(content)
    else:
        # Never interpret a path supplied by a receipt. Verify before any removal.
        for name in reversed(data):
            if read_file(destination, name) != data[name]:
                raise ValueError(f"Modified file or different release: {name}")
        if not dry_run:
            directories = set()
            for name, content in data.items():
                path = destination / name
                if read_file(destination, name) != content:
                    raise ValueError(f"Changed during removal: {name}")
                path.unlink()
                directories.update((destination / p) for p in Path(name).parents if p != Path("."))
            for directory in sorted(directories, key=lambda p: len(p.parts), reverse=True):
                if not any(directory.iterdir()):
                    directory.rmdir()
    print("DRY RUN" if dry_run else "OK", action, destination, len(data), "files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "uninstall"])
    parser.add_argument("target", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="Check without writing")
    args = parser.parse_args()
    try:
        run(args.action, args.target, args.dry_run)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
