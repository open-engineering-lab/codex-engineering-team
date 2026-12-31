"""Revision-keyed cache for the installed analytic calculation methods."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sqlite3
import sys

import engineering_calculations
import memory

CACHE_CONTRACT = 1
CORE_FILE = Path(engineering_calculations.__file__).resolve()
CORE_SHA = memory.digest(CORE_FILE.read_bytes())


def local_ops():
    source = memory.HOME_DIR / "resource-optimizer/local_ops.py"
    spec = spec_from_file_location("ew_local_ops", source)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def calculation(project, method, inputs, *, dependencies=(), use_cache=True, cache_dir=None):
    root = Path(project).resolve(strict=True)
    if not root.is_dir() or not isinstance(inputs, dict):
        raise ValueError("Нужны каталог проекта и объект входных данных.")

    def evaluate():
        return {key: list(value) for key, value in engineering_calculations.calculate(method, **inputs).items()}

    state_dir = memory.HOME_DIR / "resource-optimizer/state"
    if use_cache:
        config = state_dir / "components.json"
        if config.is_file():
            settings = memory.decode(config.read_bytes())
            if not isinstance(settings, dict) or type(settings.get("cache", True)) is not bool:
                raise ValueError("Некорректный параметр cache в настройках CRO.")
            use_cache = settings.get("cache", True)
    if not use_cache:
        return {"cache": "bypass", "method": method, "result": evaluate()}
    backend = local_ops()
    paths = sorted({memory.ew.inside(root, path) for path in dependencies})

    def stamps():
        return [(str(path.relative_to(root)), backend.file_hash(path)) for path in paths]

    signature = stamps()
    if backend.file_hash(CORE_FILE) != CORE_SHA:
        raise ValueError("Исходный модуль изменился. Запустите новый процесс.")
    key = backend.sha(backend.encode({
        "scope": "engineering-calculations", "contract": CACHE_CONTRACT,
        "python": list(sys.version_info[:3]), "workspace": str(root),
        "method": method, "inputs": inputs, "source_sha256": CORE_SHA, "dependencies": signature,
    }).encode("utf-8"))

    def compute():
        result = evaluate()
        if stamps() != signature:
            raise ValueError("Входной файл изменился во время расчёта.")
        return result

    cache_dir = cache_dir or state_dir
    result, hit = backend.lookup(cache_dir, key, compute)
    if stamps() != signature:
        raise ValueError("Входной файл изменился во время чтения результата.")
    return {"cache": "hit" if hit else "miss", "method": method, "result": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("method")
    parser.add_argument("inputs", help="Путь к JSON с парами [значение, единица] внутри проекта")
    parser.add_argument("--dep", action="append", default=[])
    parser.add_argument("--no-cache", action="store_true")
    args = parser.parse_args()
    try:
        root = args.project.resolve(strict=True)
        inputs = memory.decode(memory.ew.inside(root, args.inputs).read_bytes())
        result = calculation(root, args.method, inputs, dependencies=args.dep, use_cache=not args.no_cache)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except (ValueError, OSError, TypeError, KeyError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
