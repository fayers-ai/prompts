"""Model facts that templates read from the fai-core definitions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core import ForkParam, ToolRole
from fai_core.definitions.ai.models.levels import Frontier, Low, Mid
from jinja2 import pass_context

from llm_prompts.render.core.features import build_features
from llm_prompts.render.core.frontend import current_frontend, prompt_roots

if TYPE_CHECKING:
    from fai_core import Frontend
    from jinja2.runtime import Context

    from llm_prompts.render.core.features import FaiFeatures

_LEVELS = {
    "low": (Low, "Lookup"),
    "mid": (Mid, "Mechanical"),
    "frontier": (Frontier, "Judgment"),
}
_CROSS_AUTHORS = 2


@pass_context
def delegate_tier(context: Context, level: str) -> str:
    """Name the delegate tier for a model level on the frontend being rendered for.

    Args:
        context: Render context, whose ``AGENT`` names the frontend.
        level: ``low``, ``mid`` or ``frontier``.

    Returns:
        The tier that the reachable models at the level share, title-cased, else
        the level's generic name.

    Raises:
        ValueError: If ``level`` is not a known level.
    """
    if level not in _LEVELS:
        msg = f"unknown model level: {level!r}"
        raise ValueError(msg)
    model_level, generic = _LEVELS[level]
    tiers = {
        model.tier
        for model in current_frontend(context).reachable_models()
        if issubclass(model, model_level)
    }
    return tiers.pop().title() if len(tiers) == 1 else generic


def _cross_author(frontend: type[Frontend], features: FaiFeatures) -> bool:
    """Report whether a delegate can run on another author's model.

    Args:
        frontend: The frontend whose models and fork params are read.
        features: The frontend's fai features.

    Returns:
        True when the frontend reaches 2 or more model authors and a delegate's
        model can be set.
    """
    model_settable = ForkParam.MODEL in frontend.fork_params or any(
        tool.get("role") == ToolRole.SPAWN_AGENT.value and "model" in tool["params"]
        for tool in features["tools"].values()
    )
    return model_settable and len(frontend.model_authors()) >= _CROSS_AUTHORS


def frontend_cross_author_delegates(frontend: type[Frontend]) -> bool:
    """Report whether a frontend has cross-author delegates, with no render context.

    Args:
        frontend: The frontend to check.

    Returns:
        True when a delegate can run on another author's model.
    """
    return _cross_author(frontend, build_features(frontend, prompt_roots()))


@pass_context
def cross_author_delegates(context: Context) -> bool:
    """Report whether the frontend being rendered for has cross-author delegates.

    Args:
        context: Render context, whose ``AGENT`` names the frontend and whose
            ``FEATURES`` holds its fai features.

    Returns:
        True when a delegate can run on another author's model.
    """
    return _cross_author(current_frontend(context), context["FEATURES"])
