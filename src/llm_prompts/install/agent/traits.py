"""Prompt text that install adds for the traits of a variant's model."""

from __future__ import annotations

from fai_core import ModelTrait

from llm_prompts.models import definitions as model_definitions
from llm_prompts.render.template import substitute_variables

_BREVITY_INCLUDE = '{% include "shared/includes/traits/yappy-brevity.md" %}'


def model_traits(model_value: str) -> frozenset[ModelTrait]:
    """Return the traits of the model a variant requests.

    Args:
        model_value: The variant's resolved ``model`` value.

    Returns:
        The traits of the model with this id or long-context id, else none.
    """
    for model in model_definitions.load().values():
        if model_value in {model.id, model.long_context_id}:
            return model.traits
    return frozenset()


def append_trait_lines(
    content: str, model_value: str, variables: dict[str, str]
) -> str:
    """Append the lines a variant's model traits call for to its definition.

    Args:
        content: Generated variant definition.
        model_value: The variant's resolved ``model`` value.
        variables: Variables the included text is rendered with.

    Returns:
        The definition, ending in the brevity line for a yappy model.
    """
    if ModelTrait.YAPPY not in model_traits(model_value):
        return content
    line = substitute_variables(_BREVITY_INCLUDE, variables).strip()
    return f"{content.rstrip()}\n\n{line}\n"
