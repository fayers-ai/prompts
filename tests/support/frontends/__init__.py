"""A test copy of a core frontend, and a helper that renders template text for it."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts import frontends
from llm_prompts.guards.push.submission import prompt_roots
from llm_prompts.render.core.features import build_features
from llm_prompts.render.template import substitute_variables

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend
    import pytest


def new_frontend(  # ruff: ignore[non-empty-init-module]
    monkeypatch: pytest.MonkeyPatch,
    like: type[Frontend] = Pi,
    **overrides: object,
) -> type[Frontend]:
    """Register a copy of ``like`` under a name no core frontend uses.

    The copy is also registered through ``TEST_FRONTENDS_ENV``, so a subprocess sees it.
    Monkeypatch undoes both registrations.

    Returns:
        The copy, which ``frontends.get`` returns for the rest of the test.
    """
    name = "acme"
    number = 1
    while name in frontends.names():
        number += 1
        name = f"acme-{number}"
    frontends.copy_frontend(like, name, overrides)
    spec = os.environ.get(frontends.TEST_FRONTENDS_ENV, "")
    monkeypatch.setenv(
        frontends.TEST_FRONTENDS_ENV,
        frontends.add_copy_spec(spec, name, like.name, overrides),
    )
    return frontends.get(name)


def add_spawn_tool(overlay: Path, frontend: type[Frontend]) -> None:  # ruff: ignore[non-empty-init-module]
    """Give ``frontend`` a fork tool that spawns agents, from an overlay extension."""
    entry = overlay / frontend.name / "extensions" / "entry.ts"
    entry.parent.mkdir(parents=True)
    entry.write_text(
        "// Entry.\n// Tools: fork (params: model) (role: spawn-agent)\n",
        encoding="utf-8",
    )


def render_text(  # ruff: ignore[non-empty-init-module]
    source: str, frontend: type[Frontend], features: object | None = None
) -> str:
    """Render the template text ``source`` for ``frontend``.

    It reads no vars.json and installs nothing.

    Args:
        source: The template text.
        frontend: The frontend to render for.
        features: The fai features to render with, a ``FaiFeatures``. None builds
            those of ``frontend`` from the core prompt root and the overlays.

    Returns:
        The rendered text.
    """
    if features is None:
        features = build_features(frontend, prompt_roots())
    variables = {"AGENT": frontend.name, "FEATURES": features}
    return substitute_variables(source, variables)  # type: ignore[arg-type]
