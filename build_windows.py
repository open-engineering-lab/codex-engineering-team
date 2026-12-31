"""Build a tested Windows x64 installer from a private inventory snapshot."""
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import install

NAME = "CET-Setup-0.4.0"


def build():
    if sys.platform != "win32" or sys.maxsize <= 2**32 or platform.machine().lower() != "amd64":
        raise SystemExit("Use Windows x64 with 64-bit Python")
    output = install.ROOT.parent / (NAME + ".exe")
    if output.exists():
        raise FileExistsError(output)
    with TemporaryDirectory(prefix="cet-build-") as temp:
        work = Path(temp)
        payload = work / "payload"
        snapshot = {name: install.read_file(install.ROOT, name) for name in install.inventory()}
        for name, data in snapshot.items():
            dest = payload / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        for name in ("windows_entry.py", "install.py", "setup_gui.py", "doctor.py"):
            shutil.copyfile(install.ROOT / name, work / name)
        subprocess.run([
            sys.executable, "-I", "-m", "PyInstaller", "--onefile", "--windowed",
            "--noupx", "--name", NAME, "--add-data", "payload:.", "windows_entry.py",
        ], cwd=work, check=True)
        exe = work / "dist" / output.name
        subprocess.run([exe, "--self-test"], cwd=work / "dist", timeout=120, check=True)
        if snapshot != {n: install.read_file(install.ROOT, n) for n in install.inventory()}:
            raise RuntimeError("Release inventory changed during build")
        with exe.open("rb") as src, output.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        print(output, len(snapshot), "files")


if __name__ == "__main__":
    build()
