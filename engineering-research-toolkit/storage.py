import contextlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

@contextlib.contextmanager
def exclusive(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(directory / '.writer.sqlite', timeout=120)) as db:
        db.execute('BEGIN IMMEDIATE')
        yield

def replace_text(path, text):
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf8') as stream:
            stream.write(text)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
