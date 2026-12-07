"""Write text and JSON files atomically."""

from __future__ import annotations

import json
import os
import shutil
import threading
from pathlib import Path
from typing import Any


def _give_mode(scratch: Path, target: Path, mode: int | None) -> None:
    """Give ``scratch`` ``mode``, else the mode of an existing ``target``."""
    if mode is not None:
        scratch.chmod(mode)
    elif target.exists():
        shutil.copymode(target, scratch)


def write_text_atomic(path: Path, text: str, mode: int | None = None) -> None:
    """Write ``text`` to ``path`` through a scratch file and a rename.

    A symlink is followed, so the scratch file sits beside its target and the link stays.
    The scratch file is owner-only until it takes an existing file's mode, so a
    new file stays owner-only unless ``mode`` is given. An existing file stays untouched when the write fails.
    """
    path = Path(os.path.realpath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    scratch.unlink(missing_ok=True)
    try:
        os.close(os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        scratch.write_text(text, encoding="utf-8")
        _give_mode(scratch, path, mode)
        scratch.replace(path)
    except BaseException:
        scratch.unlink(missing_ok=True)
        raise


def write_json_atomic(path: Path, data: Any) -> None:
    """Write ``data`` as indented JSON to ``path`` through a scratch file and a rename."""
    write_text_atomic(path, json.dumps(data, indent=2) + "\n")
