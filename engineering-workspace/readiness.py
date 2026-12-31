"""Read-only readiness passport for a specific project registry revision."""
import argparse
import json
from pathlib import Path
import sys

from dependencies import Graph
import memory
from memory import ew

LEVELS = ("calculation", "self_check", "independent_audit", "documentation", "user_acceptance")


def passport(project, evidence=None, required_targets=()):
    required_targets = tuple(required_targets)
    root, path = memory.registry(project)
    raw = path.read_bytes()
    data, _ = memory.base_state(raw)
    sha = memory.digest(raw)
    errors, warnings = ew.check(root, data)
    graph = Graph(root, data)
    results = graph.results()
    for ref in graph.nodes:
        if ref.startswith("parameters/") and (problem := graph.parameter_problem(ref)):
            errors.append(f"{ref}: {problem}")
    if not results:
        errors.append("Нет зарегистрированных результатов со снимком зависимостей")
    for ref, row in graph.nodes.items():
        if ref.startswith("parameters/") and row.get("status") == "conflict":
            errors.append(f"{ref}: не разрешено расхождение исходных данных")
    blockers = list(errors)
    for target in required_targets:
        if target not in results:
            blockers.append(f"{target}: отсутствует снимок зависимостей")
    for row in results.values():
        if row["state"] == "requires_recheck":
            blockers.append(f"{row['target']}: требуется повторная проверка")
    unresolved = [row for row in data.get("open_items", [])
                  if isinstance(row, dict) and row.get("status") == "open"]

    verified = []
    missing = list(LEVELS)
    if evidence is not None:
        if not isinstance(evidence, dict) or not isinstance(evidence.get("checks"), dict):
            raise ValueError("Ожидается объект доказательств с полями registry_sha256 и checks")
        checks = evidence["checks"]
        if set(checks) - set(LEVELS):
            raise ValueError("Неизвестная проверка в протоколе")
        if evidence.get("registry_sha256") != sha:
            blockers.append("Протокол относится к другой ревизии реестра")
        else:
            actors = {}
            for stage in LEVELS:
                check = checks.get(stage)
                if check is None:
                    break
                if (not isinstance(check, dict) or type(check.get("passed")) is not bool
                        or not ew.nonempty(check.get("actor")) or not ew.nonempty(check.get("reference"))):
                    blockers.append(f"{stage}: требуется заключение, исполнитель и ссылка")
                    break
                if not check["passed"]:
                    blockers.append(f"{stage}: проверка не пройдена")
                    break
                try:
                    proof = ew.inside(root, check["reference"])
                    if not proof.is_file() or proof.stat().st_size == 0:
                        raise ValueError("подтверждающий файл отсутствует или пуст")
                    if not isinstance(check.get("sha256"), str) or ew.digest(proof) != check["sha256"].lower():
                        raise ValueError("контрольная сумма не совпала")
                except (ValueError, OSError) as exc:
                    blockers.append(f"{stage}: недоступно подтверждение ({exc})")
                    break
                actor = check["actor"].strip().casefold()
                if stage == "independent_audit" and actor in actors.values():
                    blockers.append("Независимый аудит выполнен участником расчёта или самопроверки")
                    break
                if stage == "user_acceptance" and check.get("explicit_confirmation") is not True:
                    blockers.append("Требуется явное подтверждение пользователя")
                    break
                if stage in ("documentation", "user_acceptance") and (blockers or unresolved):
                    break
                actors[stage] = actor
                verified.append({**check, "stage": stage})
                missing.remove(stage)

    # Stale inputs invalidate all levels linked to the supplied evidence.
    level = 0 if blockers and (errors or any(r["state"] == "requires_recheck" for r in results.values())
                              or any(t not in results for t in required_targets)) else len(verified)
    return {"registry_sha256": sha, "level": f"L{level}", "required_targets": list(required_targets),
            "dependencies": list(results.values()), "blockers": blockers, "warnings": warnings,
            "unresolved": unresolved, "verified": verified, "missing": missing}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--target", action="append", default=[])
    args = parser.parse_args()
    try:
        evidence = memory.decode(args.evidence.read_bytes()) if args.evidence else None
        result = passport(args.project, evidence, args.target)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(bool(result["blockers"]))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
