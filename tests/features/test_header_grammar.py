"""Tests for the structured tool, command, feature and key header lines."""

from __future__ import annotations

from fai_core import ToolRole
import pytest

from llm_prompts.render.core.headers import parse_header


def test_plain_tool_names_keep_order_with_no_params_or_role() -> None:
    header = parse_header("// Tools: work, fork\n")

    assert [tool.name for tool in header.tools] == ["work", "fork"]
    assert [list(tool.params) for tool in header.tools] == [[], []]
    assert [tool.role for tool in header.tools] == [None, None]


def test_tool_params_are_read() -> None:
    header = parse_header("// Tools: fork (params: agent, model, branch), work\n")

    assert [tool.name for tool in header.tools] == ["fork", "work"]
    assert list(header.tools[0].params) == ["agent", "model", "branch"]


def test_tool_role_is_read() -> None:
    header = parse_header("// Tools: ask (role: ask-question)\n")

    assert header.tools[0].name == "ask"
    assert header.tools[0].role == ToolRole.ASK_QUESTION


def test_role_and_params_read_in_either_order() -> None:
    header = parse_header(
        "// Tools: a (role: ask-question) (params: x, y),"
        " b (params: x, y) (role: ask-question)\n"
    )

    first, second = header.tools
    assert first.role == second.role == ToolRole.ASK_QUESTION
    assert list(first.params) == list(second.params) == ["x", "y"]


def test_unknown_role_raises_an_error_naming_it() -> None:
    with pytest.raises(ValueError, match="nope"):
        parse_header("// Tools: ask (role: nope)\n")


def test_command_names_keep_the_leading_slash() -> None:
    header = parse_header("// Commands: /afk, /back\n")

    names = [getattr(command, "name", command) for command in header.commands]
    assert names == ["/afk", "/back"]


def test_features_and_keys_are_read() -> None:
    header = parse_header("// Features: afk\n// Keys: ctrl+shift+b\n")

    assert list(header.features) == ["afk"]
    assert list(header.keys) == ["ctrl+shift+b"]


@pytest.mark.parametrize("text", ["", "// Does a thing.\n"])
def test_text_without_header_lines_gives_empty_lists(text: str) -> None:
    header = parse_header(text)

    assert not header.tools
    assert not header.commands
    assert not header.features
    assert not header.keys
