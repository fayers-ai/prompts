"""The installed frontends are discovered once per process."""

from unittest import mock

import fai_core

from llm_prompts import frontends


def test_load_discovers_installed_frontends_once() -> None:
    frontends._load_installed.cache_clear()
    with mock.patch.object(fai_core, "discover", wraps=fai_core.discover) as spy:
        frontends.load()
        frontends.load()
        frontends.names()
    assert spy.call_count == 1
