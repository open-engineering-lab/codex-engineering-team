import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time


def find_codex(base):
    name = "codex.exe" if os.name == "nt" else "codex"
    desktop_cli = os.environ.get("CODEX_APP_RUNTIME_CLI_PATH")
    if desktop_cli:
        candidate = Path(desktop_cli)
        if candidate.is_absolute() and candidate.name.lower() == name and candidate.is_file():
            return candidate

    for directory in os.get_exec_path():
        path = Path(directory.strip('"'))
        if path.is_absolute():
            candidate = path / name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate

    try:
        saved = Path((base / "codex-executable.txt").read_text(encoding="utf-8-sig").strip())
    except (OSError, UnicodeError):
        saved = Path()
    if saved.is_absolute() and saved.name.lower() == name and saved.is_file() and os.access(saved, os.X_OK):
        return saved
    raise RuntimeError("no Codex executable")


class Server:
    def __enter__(self):
        base = Path(__file__).resolve().parent
        executable = find_codex(base)
        self.p = subprocess.Popen(
            [executable, "app-server", "--listen", "stdio://"],
            cwd=base, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, encoding="utf-8",
        )
        self.inbox = queue.Queue()
        threading.Thread(target=self.read, daemon=True).start()
        self.id = 0
        try:
            self.call("initialize", {"clientInfo": {"name": "engineering_router", "version": "1.0"}})
            self.send({"method": "initialized"})
        except BaseException:
            self.__exit__()
            raise
        return self

    def read(self):
        for line in self.p.stdout:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                continue
        self.inbox.put(None)

    def send(self, item):
        self.p.stdin.write(json.dumps(item) + "\n")
        self.p.stdin.flush()

    def call(self, method, params=None):
        self.id += 1
        self.send(dict(method=method, id=self.id, **({"params":params} if params is not None else {})))
        end = time.monotonic() + 10
        while time.monotonic() < end:
            item = self.inbox.get(timeout=max(0.01, end-time.monotonic()))
            if item is None:
                break
            if item.get("id") == self.id:
                if "result" in item:
                    return item["result"]
                raise RuntimeError(method)
        raise TimeoutError(method)

    def __exit__(self, *exc):
        self.p.terminate()
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.p.stdin.close()
        self.p.stdout.close()
