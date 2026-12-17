"""Detect edited files in an installed tool package."""

from __future__ import annotations

import base64
import csv
import hashlib
from typing import TYPE_CHECKING, Any

from ..setup import _dist_infos, package_name

if TYPE_CHECKING:
    from pathlib import Path


def _edited_files(dist_info: Path) -> list[str]:
    """Return the files of an installed package that differ from the hashes in its RECORD."""
    edited = []
    for path, digest in (
        row[:2]
        for row in csv.reader(
            (dist_info / "RECORD").read_text(encoding="utf-8").splitlines()
        )
        if len(row) >= 2
    ):
        algorithm, _, expected = digest.partition("=")
        file = dist_info.parent / path
        if (
            algorithm != "sha256"
            or path.startswith("..")
            or "__pycache__" in file.parts
        ):
            continue
        try:
            actual = base64.urlsafe_b64encode(
                hashlib.sha256(file.read_bytes()).digest()
            )
        except OSError:
            edited.append(path)
            continue
        if actual.rstrip(b"=").decode() != expected:
            edited.append(path)
    return edited


def _installed_edits(owner: dict[str, Any], tool: dict[str, Any]) -> list[str]:
    """Return the files of the tool's copy in the shared env owned by ``owner`` that were edited after the install."""
    for dist_info in _dist_infos(package_name(owner), package_name(tool)):
        try:
            return _edited_files(dist_info)
        except (OSError, csv.Error, ValueError):
            continue
    return []
