"""Bring an existing pi-permission-system config in line with the shipped seed."""

from __future__ import annotations

from typing import Any

COMMIT_ALLOW = "git commit *"
COMMIT_ALLOW_OFFER = f"permission.bash.{COMMIT_ALLOW}"
V1_LINKS = frozenset({"diff-preview", "read-mcp"})


def fix_permission_config(
    config: dict[str, Any], seed: dict[str, Any], offered: list[str]
) -> tuple[bool, list[str]]:
    """Remove ``yoloMode`` and v1's links, and offer the seed's commit allow once.

    pi-permission-system 45 and later ignore ``yoloMode``. The allow goes right
    after the last ``git`` ask rule the seed ships, so a commit message holding
    ``push`` or ``-f`` does not prompt and the user's later rules still win.
    The user's own links stay. A chain with no link left goes too.

    Args:
        config: The user's pi-permission-system config, changed in place.
        seed: The shipped pi-permission-system config.
        offered: Dotted seed keys offered at earlier installs for this file.

    Returns:
        Whether ``config`` changed, and ``offered`` with each offer recorded.
    """
    changed = "yoloMode" in config
    config.pop("yoloMode", None)
    permission = config.get("permission")
    bash = permission.get("bash") if isinstance(permission, dict) else None
    seed_bash = seed.get("permission", {}).get("bash", {})
    if (
        isinstance(bash, dict)
        and seed_bash.get(COMMIT_ALLOW) == "allow"
        and COMMIT_ALLOW_OFFER not in offered
    ):
        offered = sorted({*offered, COMMIT_ALLOW_OFFER})
        seed_asks = {
            key
            for key, action in seed_bash.items()
            if key.startswith("git ") and action == "ask"
        }
        asks = [i for i, key in enumerate(bash) if key in seed_asks]
        if asks and COMMIT_ALLOW not in bash:
            items = list(bash.items())
            items.insert(asks[-1] + 1, (COMMIT_ALLOW, "allow"))
            config["permission"]["bash"] = dict(items)
            changed = True
    chain = config.get("authorizerChain")
    if isinstance(chain, list) and any(link in V1_LINKS for link in chain):
        config["authorizerChain"] = [link for link in chain if link not in V1_LINKS]
        if not config["authorizerChain"]:
            del config["authorizerChain"]
        changed = True
    return changed, offered
