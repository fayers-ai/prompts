"""The pi-context ``forks.json`` content built from ``config.toml``."""

from __future__ import annotations

import json
from pathlib import Path

from ..tools.setup import read_config
from .afk import afk_factor


def fork_limits_json() -> str:
    """Return the ``[forks]`` and ``[work]`` limits, the file-length limit, its test-file pattern and the maintenance settings as pi-context JSON."""
    from ..config.settings import configured
    from ..guards.quality_limits import TEST_PATH

    limit = read_config().get("forks", {}).get("max_live")
    values = {
        "afkFactor": afk_factor(),
        "maxLive": limit,
        "maxReaders": configured("forks.max_readers"),
        "maxWork": configured("work.max_in_flight"),
        "maxWorkAfk": configured("work.afk_max_in_flight"),
        "maxFileLines": configured("quality.max_file_lines"),
        "testPath": TEST_PATH.pattern,
        "maintenance": configured("maintenance.enabled") or None,
        "maintenanceDir": str(Path(str(dir_)).expanduser())
        if (dir_ := configured("maintenance.dir"))
        else None,
    }
    return (
        json.dumps({key: value for key, value in values.items() if value is not None})
        + "\n"
    )
