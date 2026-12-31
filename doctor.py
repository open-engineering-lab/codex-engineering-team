"""Read-only offline diagnostics. Pass a project path to verify an installation."""
import argparse
import hashlib
from importlib import metadata, util
import json
import os
from pathlib import Path
import platform
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import install


def diagnose(target=None):
    """Return (success, report). Never import or run anything from TARGET."""
    root = install.ROOT if target is None else Path(os.path.abspath(target))
    info = [str(root), f"Python {platform.python_version()} / {platform.system()}",
            "Tkinter (optional): " + ("found" if util.find_spec("tkinter") else "missing")]
    for package in ("openpyxl", "ezdxf", "pypdf", "python-docx"):
        try:
            version = metadata.version(package)
        except metadata.PackageNotFoundError:
            version = "missing"
        info.append(f"{package} (optional): {version}")
    errors = []
    if sys.version_info < (3, 11):
        errors.append("Python 3.11+ required")
    try:
        for part in (*reversed(root.parents), root):
            install.reject_link(part)
        names = list(install.inventory())
        # Read only allowlisted paths, even if the receipt was edited.
        expected = None
        if target is not None or os.path.lexists(root / install.RECEIPT):
            expected = json.loads(install.read_file(root, install.RECEIPT))
            if not isinstance(expected, dict) or set(expected) != set(names):
                raise ValueError("Invalid receipt or different release")
        elif not (root / "README.md").is_file():
            raise ValueError("Missing installation receipt")
        for name in names:
            try:
                data = install.read_file(root, name)
                if expected is not None and hashlib.sha256(data).hexdigest() != expected[name]:
                    errors.append(f"Checksum mismatch: {name}")
                elif root != install.ROOT and data != install.read_file(install.ROOT, name):
                    errors.append(f"Different release: {name}")
                elif not data:
                    errors.append(f"Empty file: {name}")
            except (OSError, ValueError) as exc:
                errors.append(str(exc))
        info.append(f"{len(names)} files / " + ("SHA-256" if expected is not None else "source inventory"))
    except (OSError, ValueError, RecursionError) as exc:
        errors.append(str(exc))
    return not errors, "\n".join(info + errors + ["FAILED" if errors else "OK"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", type=Path, metavar="TARGET")
    ok, report = diagnose(parser.parse_args().target)
    print(report)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
