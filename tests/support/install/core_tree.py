"""A synthetic prompts tree for the install tests that need rules, skills and agents."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

AGENT_ROLES = ("coordinator", "reasoner", "reviewer", "surveyor", "worker")
_SKILLS = ("tdd", "git-usage", "pickup", "todos", "pr-review")
_ADDITIONS = {
    "reviewer": {
        "disallowedTools": ["ask_user", "source_check"],
        "subagent_skills": ["git-usage", "pr-review"],
    },
    "surveyor": {
        "disallowedTools": ["ask_user", "source_check"],
        "subagent_skills": ["git-usage"],
    },
    "worker": {
        "disallowedTools": ["ask_user", "source_check"],
        "subagent_skills": ["git-usage", "tdd", "pi-processes?"],
    },
    "reasoner": {"allowed_subagents": ["Explore"]},
    "coordinator": {"tools": ["codemode"], "allowed_subagents": ["Explore"]},
}
CORE_FILES = {
    "shared/rules/000-context-window-canary.md": ("# Canary\n\nCanary body.\n"),
    "shared/rules/agent-teams.md": (
        "---\n"
        "roles: lead\n"
        "load_when: [has:agent-messaging, has:task-list, "
        "env:CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS]\n"
        "---\n"
        "\n"
        "# Agent teams\n"
        "\n"
        "Teams body.\n"
    ),
    "shared/rules/ask-user.md": (
        "---\n"
        "audience: main\n"
        "roles: lead\n"
        "load_when: tool-role:ask-question\n"
        "---\n"
        "\n"
        "# Asking the user\n"
        "\n"
        "Ask with `{{ tool_name(ToolRole.ASK_QUESTION) }}`.\n"
    ),
    "shared/rules/coding.md": (
        "---\n"
        "roles: lead, reasoner, worker, reviewer\n"
        "description: Coding guidelines\n"
        "paths: '**/*.py, **/*.ts'\n"
        "---\n"
        "\n"
        "# Coding guidelines\n"
        "\n"
        "Coding body.\n"
    ),
    "shared/rules/coding-python.md": (
        "---\n"
        "roles: reasoner, worker, reviewer\n"
        "description: Python guidelines\n"
        "paths: '**/*.py'\n"
        "---\n"
        "\n"
        "# Python coding guidelines\n"
        "\n"
        "Python body.\n"
    ),
    "shared/rules/delegation.md": (
        "---\n"
        "roles: lead, coordinator, reasoner\n"
        "audience: team\n"
        "load_when: tool-role:spawn-agent\n"
        "---\n"
        "\n"
        "# Delegation\n"
        "\n"
        "Delegation body.\n"
    ),
    "shared/rules/git.md": (
        "---\nroles: lead, worker, reviewer\n---\n\n# Git\n\nGit body.\n"
    ),
    "shared/rules/main-replies.md": (
        "---\naudience: main\n---\n\n# Main-session replies\n\nReplies body.\n"
    ),
    "shared/rules/no-yap.md": (
        "---\n"
        "audience: main\n"
        "---\n"
        "\n"
        '{% if setting("output.no_yap") %}\n'
        "# No-yap mode\n"
        "\n"
        "MUST apply the `no-yap` skill.\n"
        "{% endif %}\n"
    ),
    "shared/rules/test-runs.md": (
        "---\n"
        "roles: lead, reasoner, worker, reviewer\n"
        "---\n"
        "\n"
        "# Testing guidelines\n"
        "\n"
        "Testing body.\n"
    ),
    "shared/workflows/simplify.md": (
        "---\ndescription: Simplify a plan\n---\n\nReconsider.\n"
    ),
    "shared/agents/worker.md": (
        "---\n"
        "name: worker\n"
        "description: Executes a decided step.\n"
        "disallowedTools: Agent\n"
        "mcp_read_only: [memory]\n"
        "generate_variants: sonnet-low,sonnet-medium,sonnet-high,haiku-low,"
        "haiku-medium,haiku-high\n"
        "extra_variants: terra-low,terra-medium,terra-high,luna-medium,"
        "luna-high\n"
        "color: blue\n"
        "---\n"
        "\n"
        "You are a worker.\n"
    ),
    "shared/agents/surveyor.md": (
        "---\n"
        "name: surveyor\n"
        "description: Gathers facts.\n"
        "disallowedTools: Agent, Write, Edit, NotebookEdit\n"
        "mcp_read_only: [memory]\n"
        "generate_variants: sonnet-low,sonnet-medium,sonnet-high,haiku-low,"
        "haiku-medium,haiku-high\n"
        "extra_variants: terra-low,terra-medium,terra-high,luna-medium,"
        "luna-high\n"
        "color: yellow\n"
        "---\n"
        "\n"
        "You are a surveyor.\n"
    ),
    "shared/agents/reasoner.md": (
        "---\n"
        "name: reasoner\n"
        "description: Settles a design.\n"
        "disallowedTools: Write, Edit, NotebookEdit\n"
        "mcp_read_only: [memory]\n"
        "generate_variants: opus-medium,opus-high,opus-xhigh\n"
        "extra_variants: sol-medium,sol-high,sol-xhigh\n"
        "color: green\n"
        "---\n"
        "\n"
        "You are a reasoner.\n"
    ),
    "shared/agents/reviewer.md": (
        "---\n"
        "name: reviewer\n"
        "description: Reviews a diff.\n"
        "disallowedTools: Agent, Write, Edit, NotebookEdit\n"
        "mcp_read_only: [memory]\n"
        "generate_variants: opus-medium,opus-high\n"
        "color: red\n"
        "---\n"
        "\n"
        "You are a reviewer.\n"
    ),
    "shared/agents/eagle-vision-checker.md": (
        "---\n"
        "name: eagle-vision-checker\n"
        "description: Judges a brief.\n"
        "omitClaudeMd: true\n"
        "tools: StructuredOutput, Read\n"
        "mcp_read_only: [memory]\n"
        "generate_variants: haiku-low\n"
        "color: green\n"
        "---\n"
        "\n"
        "You are a checker.\n"
    ),
    "shared/agents/eagle-vision-runner.md": (
        "---\n"
        "name: eagle-vision-runner\n"
        "description: Runs a script.\n"
        "omitClaudeMd: true\n"
        "tools: Write, Bash, Read, StructuredOutput, Skill\n"
        "mcp_read_only: [memory]\n"
        "generate_variants: haiku-low\n"
        "color: green\n"
        "---\n"
        "\n"
        "You are a runner.\n"
    ),
    "claude-code/agents/coordinator.md": (
        "---\n"
        "name: coordinator\n"
        "description: Breaks a design down.\n"
        "tools: Agent, ToolSearch, TaskCreate, TaskGet, TaskList, "
        "TaskUpdate, SendMessage, mcp__memory__*\n"
        "mcp_read_only: [memory]\n"
        "generate_variants: sonnet-low,sonnet-medium,opus-medium,opus-high\n"
        "extra_variants: terra-low,terra-medium,sol-medium,sol-high\n"
        "color: purple\n"
        "---\n"
        "\n"
        "You are a coordinator.\n"
    ),
    "pi/agents/Explore.md": (
        "---\n"
        "name: Explore\n"
        "description: Searches code.\n"
        "tools: Read, Grep, Glob\n"
        "mcp_read_only: [memory]\n"
        "model: haiku\n"
        "effort: off\n"
        "skills: true\n"
        "omitClaudeMd: true\n"
        "---\n"
        "\n"
        "You search.\n"
    ),
    "pi/agent-additions.json": json.dumps(_ADDITIONS),
    **{
        f"shared/skills/{name}/SKILL.md": (
            f"---\nname: {name}\ndescription: The {name} skill.\n---\n\n# {name}\n"
        )
        for name in _SKILLS
    },
}


def write_tree(root: Path, files: Mapping[str, str]) -> None:
    """Write each file's text to its path under ``root``."""
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
