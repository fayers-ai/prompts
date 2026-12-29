"""CLI binaries, headless flags and tool names come from core CLI facts."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.pi import models as pi_models

if TYPE_CHECKING:
    from collections.abc import Iterator

    from conftest import FakeSubprocess


@pytest.fixture
def _fresh_catalogue() -> Iterator[None]:
    pi_models.catalogue.cache_clear()
    yield
    pi_models.catalogue.cache_clear()


@pytest.mark.usefixtures("_fresh_catalogue")
def test_pi_catalogue_maps_each_listed_model_to_itself(
    fake_subprocess: FakeSubprocess,
) -> None:
    fake_subprocess.on_match(
        lambda argv: argv[1:] == list(Pi.cli().list_models),
        stdout="provider model\nanthropic claude-x\n",
    )
    with patch("llm_prompts.pi.models.shutil.which", return_value=f"/bin/{Pi.name}"):
        assert pi_models.catalogue() == {"anthropic/claude-x": "anthropic/claude-x"}


@pytest.mark.usefixtures("_fresh_catalogue")
def test_pi_catalogue_is_empty_without_the_cli_binary() -> None:
    with patch("llm_prompts.pi.models.shutil.which", return_value=None):
        assert pi_models.catalogue() == {}
