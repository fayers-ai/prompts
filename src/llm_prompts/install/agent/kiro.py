"""Add and remove llm-prompts resource entries in a Kiro agent config."""

import json
from pathlib import Path

from llm_prompts.common.console import log
from llm_prompts.common.exit_reason import ExitReason


def patch_resources(agent_config_path: str, new_resources: list[str]) -> None:
    """Merge resource URIs into a Kiro agent config JSON file, without duplicates.

    Args:
        agent_config_path: Path to the agent JSON file to patch.
        new_resources: Resource URIs to add.

    Raises:
        ExitReason: Where the config file does not exist.
    """
    config_path = Path(agent_config_path)
    if not config_path.exists():
        log("error", f"{config_path} does not exist")
        raise ExitReason("agent_config_missing")

    config = json.loads(config_path.read_text(encoding="utf-8"))
    existing: list[str] = config.get("resources", [])

    added = 0
    for resource in new_resources:
        if resource not in existing:
            existing.append(resource)
            added += 1

    config["resources"] = existing
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    if added:
        log("success", f"Patched {config_path} with {added} resource(s).")
    else:
        log("debug", f"{config_path} already has all resource entries.")


def unpatch_resources(agent_config_path: str, old_resources: list[str]) -> None:
    """Remove resource URIs from a Kiro agent config JSON file.

    Args:
        agent_config_path: Path to the agent JSON file to unpatch.
        old_resources: Resource URIs to remove.
    """
    config_path = Path(agent_config_path)
    if not config_path.exists():
        return

    config = json.loads(config_path.read_text(encoding="utf-8"))
    existing: list[str] = config.get("resources", [])
    to_remove = set(old_resources)
    filtered = [r for r in existing if r not in to_remove]

    if filtered != existing:
        config["resources"] = filtered
        config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        removed = len(existing) - len(filtered)
        log("success", f"Removed {removed} resource(s) from {config_path}.")
