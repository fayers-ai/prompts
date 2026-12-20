"""The code hosts come from fai-core, so a new host needs no edit here."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import fai_core
from fai_core import CodeHost, CodeHostName
from mypy import api as mypy_api
import pytest

from llm_prompts import code_hosts

if TYPE_CHECKING:
    from pathlib import Path


class Codeberg(CodeHost):
    """A host that core does not define."""

    hostnames = ("codeberg.org",)
    api_url = "https://codeberg.org/api/v1"


def test_a_new_core_code_host_is_public_without_a_prompts_edit() -> None:
    hostnames = code_hosts.public_hostnames(discover=lambda: (Codeberg,))
    assert hostnames == {"codeberg.org"}


def test_core_hosts_are_the_public_hosts() -> None:
    expected = {"github.com", "gitlab.com", "bitbucket.org"}
    assert code_hosts.public_hostnames() >= expected


def test_an_unknown_host_name_is_reported() -> None:
    with pytest.raises(fai_core.UnknownDefinitionError, match="nope"):
        code_hosts.named(cast("CodeHostName", "nope"))


def test_a_shipped_host_is_found_by_its_typed_name() -> None:
    assert code_hosts.named(CodeHostName.GITLAB).name == CodeHostName.GITLAB


def test_a_misspelled_host_name_fails_the_type_check(tmp_path: Path) -> None:
    source = tmp_path / "typo.py"
    source.write_text(
        "from llm_prompts import code_hosts\n\ncode_hosts.named('gitlabb')\n"
    )
    report, _, status = mypy_api.run([str(source)])
    assert status == 1
    assert "arg-type" in report
