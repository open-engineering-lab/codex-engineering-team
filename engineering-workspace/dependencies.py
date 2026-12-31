"""Снимки зависимостей результатов в реестре schema_version 1."""
import argparse
from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path
import sys

import memory
from memory import ew
from model_types import validate_parameter

KIND = memory.DEPENDENCY_KIND
PREFIX = memory.DEPENDENCY_PREFIX
GROUPS = ("parameters", "documents", "calculations", "decisions", "verification",
          "assumptions", "next_tasks")


def key(ref):
    group, sep, ident = ref.partition("/")
    if not sep or group not in GROUPS or not ident:
        raise ValueError("Ссылка должна иметь вид группа/ID")
    return group, ident


def fingerprint(row):
    return memory.digest(json.dumps(row, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode())


class Graph:
    def __init__(self, project, data):
        self.root = Path(project).resolve()
        self.nodes = {}
        self.baselines = {}
        self.revisions = {}
        self._document_checks = {}
        self._parameter_checks = {}
        for group in GROUPS:
            for row in data.get(group, []):
                if not isinstance(row, dict) or not ew.nonempty(row.get("id")):
                    raise ValueError(f"Некорректная запись в {group}")
                if group == "verification" and row.get("kind") == KIND:
                    target = row["target"]
                    if target in self.baselines:
                        raise ValueError(f"Повторная базовая ревизия {target}")
                    if not isinstance(row.get("sources"), dict) or not row["sources"]:
                        raise ValueError(f"Некорректный снимок {target}")
                    self.baselines[target] = row
                    continue
                ref = group + "/" + row["id"]
                if ref in self.nodes:
                    raise ValueError(f"Повторная ссылка {ref}")
                self.nodes[ref] = row
        self.document_rows = data.get("documents", [])
        for event in data.get("changes", []):
            if not isinstance(event, dict) or event.get("kind") not in ("parameter_change", "record_change"):
                continue
            if event.get("before") is None:
                continue
            group = event.get("group", "parameters" if event["kind"] == "parameter_change" else "")
            ident = event.get("record_id", event.get("parameter_id"))
            revision = event.get("revision")
            if group not in GROUPS or not ew.nonempty(ident) or type(revision) is not int or revision <= 0:
                raise ValueError("Некорректная ревизия в истории зависимостей")
            ref = group + "/" + ident
            self.revisions[ref] = max(self.revisions.get(ref, 0), revision)

    def document_problem(self, ref):
        if ref not in self._document_checks:
            row = self.nodes.get(ref, {})
            result = None
            if row.get("status") == "superseded":
                result = "superseded"
            else:
                try:
                    path = ew.inside(self.root, row.get("path"))
                    sha = row.get("sha256")
                    if not isinstance(sha, str) or ew.digest(path).lower() != sha.lower():
                        result = "file_changed"
                except (OSError, ValueError):
                    result = "file_unavailable"
            self._document_checks[ref] = result
        return self._document_checks[ref]

    def parameter_problem(self, ref):
        if ref not in self._parameter_checks:
            self._parameter_checks[ref] = None
            if ref in self.nodes:
                try:
                    validate_parameter(self.nodes[ref], documents=self.document_rows)
                except ValueError as exc:
                    self._parameter_checks[ref] = str(exc)
        return self._parameter_checks[ref]

    def watched(self, refs):
        watched = dict.fromkeys(refs)
        for ref in refs:
            row = self.nodes.get(ref, {})
            if ref.startswith("parameters/") and ew.nonempty(row.get("source_doc")):
                watched["documents/" + row["source_doc"]] = None
        return watched

    def upstream(self, target, sources):
        upstream = dict.fromkeys(sources)
        for ref in self.watched((target, *sources)):
            if ref != target:
                upstream[ref] = None
        # D -> p -> D is also a cycle when p cites the document D.
        for source in sources:
            if source.startswith("parameters/"):
                source_doc = self.nodes.get(source, {}).get("source_doc")
                if target == "documents/" + str(source_doc):
                    upstream[target] = None
        return upstream

    def states(self):
        order = TopologicalSorter({
            ref: [source for source in self.upstream(ref, snap["sources"]) if source in self.baselines]
            for ref, snap in self.baselines.items()
        })
        try:
            refs = tuple(order.static_order())
        except CycleError as exc:
            raise ValueError("Цикл зависимостей: " + " → ".join(exc.args[1])) from exc
        done = {}
        for ref in refs:
            snap = self.baselines[ref]
            reasons = {}
            expected = {ref: snap["target_sha256"], **snap["sources"]}
            for node, sha in expected.items():
                if node not in self.nodes or fingerprint(self.nodes[node]) != sha:
                    reasons[node] = None
            for node in self.watched(expected):
                if node.startswith("documents/") and self.document_problem(node):
                    reasons[node] = None
                if node.startswith("parameters/") and self.parameter_problem(node):
                    reasons[node] = None
                # For R2 snapshots binding time is unavailable. A recorded change
                # conservatively requires one fresh check before using the result.
                if self.revisions.get(node, 0) != snap.get("revisions", {}).get(node, 0):
                    reasons[node] = None
            for node, sha in snap.get("provenance_sha256", {}).items():
                if node not in self.nodes or fingerprint(self.nodes[node]) != sha:
                    reasons[node] = None
            for source in self.upstream(ref, snap["sources"]):
                prior = snap.get("source_baselines", {}).get(source)
                current = fingerprint(self.baselines[source]) if source in self.baselines else None
                if prior != current or done.get(source):
                    reasons[source] = None
            done[ref] = list(reasons)
        return {ref: done[ref] for ref in self.baselines}

    def results(self):
        return {ref: {"target": ref, "state": "requires_recheck" if causes else "unchanged",
                      "causes": causes} for ref, causes in self.states().items()}


def load_graph(project):
    root, path = memory.registry(project)
    raw = path.read_bytes()
    data, _ = memory.base_state(raw)
    return memory.digest(raw), Graph(root, data)


def bind(project, target, sources, expected_sha, evidence):
    rev, graph = load_graph(project)
    if rev != expected_sha:
        raise ValueError("Устаревший SHA-256")
    if not sources or not evidence.strip():
        raise ValueError("Укажите исходные данные и основание проверки")
    for ref in [target, *sources]:
        key(ref)
        if ref not in graph.nodes:
            raise ValueError("Не найдена запись " + ref)
    check = graph.states()
    upstream = graph.upstream(target, sources)
    if any(check.get(s) for s in upstream):
        raise ValueError("Исходный результат требует повторной проверки")
    expected = {ref: fingerprint(graph.nodes[ref]) for ref in [target, *sources]}
    watched = graph.watched(expected)
    provenance = {}
    for ref in watched:
        if ref.startswith("parameters/") and (problem := graph.parameter_problem(ref)):
            raise ValueError(f"{ref}: {problem}")
        if ref.startswith("documents/"):
            if graph.document_problem(ref):
                raise ValueError("Не подтверждена ревизия документа " + ref)
            if ref not in expected:
                provenance[ref] = fingerprint(graph.nodes[ref])
    row = {
        "id": PREFIX + target, "kind": KIND, "target": target,
        "target_sha256": expected[target], "sources": {s: expected[s] for s in sources},
        "evidence": evidence, "revisions": {ref: graph.revisions.get(ref, 0) for ref in watched},
        "provenance_sha256": provenance,
        "source_baselines": {s: fingerprint(graph.baselines[s]) for s in upstream if s in graph.baselines},
    }
    if target in graph.baselines and graph.baselines[target]["sources"].keys() != row["sources"].keys():
        raise ValueError("Для изменения состава зависимостей заведите новую ревизию результата")
    if "verification/" + row["id"] in graph.nodes:
        raise ValueError("ID контрольной записи занят")
    graph.baselines[target] = row
    graph.states()
    return memory.put_dependency_baseline(project, row, expected_sha)


def report(project):
    rev, graph = load_graph(project)
    return {"sha256": rev, "results": list(graph.results().values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").add_argument("project")
    bind_parser = sub.add_parser("bind")
    for field in ("project", "target", "sources"):
        bind_parser.add_argument(field, **({"nargs": "+"} if field == "sources" else {}))
    bind_parser.add_argument("--expect-sha256", required=True)
    bind_parser.add_argument("--evidence", required=True)
    args = parser.parse_args()
    try:
        if args.cmd == "status":
            result = report(args.project)
        else:
            result = bind(args.project, args.target, args.sources, args.expect_sha256, args.evidence)
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, OSError, TypeError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
