"""A fake ``gh`` that reports a full review queue."""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

_FAKE_GH = """\
#!{python}
import sys
args = " ".join(sys.argv[1:])
pulls = "\\n".join(["me"] * 50) if "pulls" in args else ""
print("me" if " user " in f" {{args}} " else pulls)
"""


def path_at_review_limit(tmp_path: Path) -> str:
    """Write the fake ``gh`` under ``tmp_path``.

    Returns:
        A ``PATH`` that finds the fake ``gh`` first.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(_FAKE_GH.format(python=sys.executable))
    gh.chmod(0o755)
    return f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
