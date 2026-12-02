"""Writing the app's files: atomically and readable only by the user."""

import contextlib
import os
import tempfile
from pathlib import Path


def write_private(path, text):
    """Replaces path with text in one step. The file gets mode 0600, a new
    folder 0700 – the places are a location history. Every write uses its own
    temporary file, so the app and the background service never share one."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
