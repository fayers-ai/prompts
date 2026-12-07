"""Tests for bringing a pi-permission-system config in line with the seed."""

from __future__ import annotations

from typing import Any

from llm_prompts.pi.permission_seed import READ_MCP_OFFER, fix_permission_config

SEED = {"authorizerChain": ["diff-preview", "read-mcp"]}


def test_adds_the_read_mcp_link_once_after_the_users_links() -> None:
    config: dict[str, Any] = {"authorizerChain": ["my-judge"]}
    changed, offered = fix_permission_config(config, SEED, [])
    assert changed
    assert config["authorizerChain"] == ["my-judge", "read-mcp"]
    assert READ_MCP_OFFER in offered

    config["authorizerChain"] = ["my-judge"]
    assert fix_permission_config(config, SEED, offered) == (False, offered)
    assert config["authorizerChain"] == ["my-judge"]
