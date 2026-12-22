"""Run the ``install`` command."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

from llm_prompts.common import telemetry
from llm_prompts.common.console import log

if TYPE_CHECKING:
    import argparse

from .constants import _AGENTS


def run_install(args: argparse.Namespace, run: telemetry.Run) -> None:
    """Run the ``install`` command."""
    from llm_prompts.tools.auto_update import LOCK_FD_ENV

    if args.root:
        log(
            "info",
            "[root] Skipping setup, hook and memory installs: they cannot target --root.",
        )
    if not args.no_update and not args.root:
        from llm_prompts.tools.setup import (
            config_path,
            detect_stale_local_tools,
            run_setup,
        )

        stale = detect_stale_local_tools()
        if config_path().exists():
            run_setup(force_reinstall=stale or None)
            child_env = {
                **os.environ,
                telemetry.RESUME_ENV: json.dumps(run.hand_over()),
            }
            result = subprocess.run(
                [sys.argv[0], "install", args.agent]
                + (["--verbose"] if args.verbose else [])
                + (["--agent-config", args.agent_config] if args.agent_config else [])
                + ["--no-update"],
                check=False,
                env=child_env,
                pass_fds=(int(os.environ[LOCK_FD_ENV]),),
            )
            sys.exit(result.returncode)

    from llm_prompts.install import main as install_main

    agent_names = list(_AGENTS) if args.agent == "all" else [args.agent]
    install_failure = install_main(agent_names, verbose=args.verbose, root=args.root)

    if "claude-code" in agent_names:
        from llm_prompts.install import (
            try_allow_update_claude_code,
            try_install_hooks_claude_code,
            try_install_memory_claude_code,
        )

        if not args.root:
            try_install_hooks_claude_code()
            try_install_memory_claude_code()
        try_allow_update_claude_code()

    if "codex" in agent_names and not args.root:
        from llm_prompts.codex_hooks import try_install_codex

        try_install_codex(memory=True)

    if "antigravity" in agent_names and not args.root:
        from llm_prompts.install import (
            try_install_hooks_antigravity,
            try_install_memory_antigravity,
        )

        try_install_hooks_antigravity()
        try_install_memory_antigravity()

    if "opencode" in agent_names and not args.root:
        from llm_prompts.install import (
            try_install_hooks_opencode,
            try_install_memory_opencode,
        )

        try_install_hooks_opencode()
        try_install_memory_opencode()

    if "pi" in agent_names and not args.root:
        from llm_prompts.install import try_install_memory_pi

        try_install_memory_pi()

    if args.agent_config:
        from llm_prompts.install import (
            patch_kiro_agent_config,
            try_install_hooks,
            try_install_memory,
        )
        from llm_prompts.render.manifest import read_manifest, write_manifest

        patch_kiro_agent_config(args.agent_config)
        if not args.root:
            try_install_hooks(args.agent_config)
            try_install_memory(args.agent_config)

        for name in agent_names:
            existing = read_manifest().get(name, {})
            write_manifest(
                name,
                existing.get("files", []),
                agent_config=args.agent_config,
            )

    from llm_prompts import cli
    from llm_prompts.tools.services import serves_another_home
    from llm_prompts.tools.unit.stale import unit_rerendered

    if unit_rerendered() and not serves_another_home():
        cli._restart_memory_service()

    if install_failure:
        run.fail_install(install_failure)
        sys.exit(1)
