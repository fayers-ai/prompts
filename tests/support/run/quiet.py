"""Print no progress mark per test when ``PYTEST_QUIET_PROGRESS`` is set.

A run then shows only its failures and its summary line.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest


def pytest_report_teststatus(
    report: pytest.TestReport,
) -> tuple[str, str, str] | None:
    """Count each result under its outcome with an empty progress mark.

    Returns:
        The outcome with empty marks, or None to keep pytest's default.
    """
    if not os.environ.get("PYTEST_QUIET_PROGRESS"):
        return None
    if report.when == "call" or report.outcome != "passed":
        return report.outcome, "", ""
    return None
