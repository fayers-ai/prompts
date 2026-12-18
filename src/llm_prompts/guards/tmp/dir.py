"""The temp directory of the calling environment."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile

_ENV_NAMES = ("TMPDIR", "TEMP", "TMP")


def current_temp_dir() -> Path:
    """Return the temp dir the environment names now.

    ``tempfile.gettempdir`` caches its first answer for the process, so a hook child
    that inherits a module imported earlier would keep the importer's temp dir.
    """
    for name in _ENV_NAMES:
        value = os.environ.get(name)
        if value and Path(value).is_dir():
            return Path(value)
    return Path(tempfile.gettempdir())
