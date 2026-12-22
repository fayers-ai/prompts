"""Command line options of `fai-prompts dev benchmark`."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.benchmark.agents import AGENTS

if TYPE_CHECKING:
    import argparse


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the benchmark options to ``parser``."""
    add = parser.add_argument
    add(
        "--a",
        metavar="REF",
        help="First ref to run (default: the newest vX.Y.Z release tag, else origin/main. With --feature or --b-drop: origin/main).",
    )
    add(
        "--b",
        metavar="REF",
        help="Second ref to run (default: HEAD, use :worktree for uncommitted changes).",
    )
    for label in ("a", "b"):
        add(
            f"--{label}-tool",
            action="append",
            metavar="NAME=SOURCE",
            help=f"Use this source for a configured tool in ref {label.upper()}. Repeatable.",
        )
    add(
        "--b-env",
        action="append",
        metavar="NAME=VALUE",
        help="Set this environment variable for the agents of ref B only. Repeatable.",
    )
    add(
        "--b-drop",
        action="append",
        metavar="RULE",
        help="Leave this shared rule out of ref B's build. Repeatable. `all` alone leaves out every shared rule. Without --scenario, only the scenarios that cover a named rule run, with the base scenarios they extend.",
    )
    add(
        "--feature",
        action="append",
        metavar="NAME",
        help="Measure a pi feature (cache-warming, context-dedupe, context-fold, test-output-fold, warm-fork, warm-fork-summary or delegate-checkpoint-nudge): A runs without it and B with it. warm-fork-summary runs A cold with a summary of the session. Repeatable.",
    )
    add(
        "--no-reuse",
        dest="reuse",
        action="store_false",
        help="Run A and B again instead of reusing finished runs whose build, scenario and settings match.",
    )
    add("--level", metavar="LEVEL", help="light, medium or heavy (default: light).")
    add("--agents", metavar="LIST", help="Comma separated agents (default: claude,pi).")
    add(
        "--model",
        action="append",
        metavar="AGENT=ID",
        help="Model id for an agent. Repeatable.",
    )
    add(
        "--repeats",
        type=int,
        metavar="N",
        help="Run every scenario this many times per agent and ref (default: one, then more while A and B differ).",
    )
    add(
        "--max-repeats",
        type=int,
        metavar="N",
        help="Most runs per scenario, agent and ref when --repeats is not given (default: 3).",
    )
    add(
        "--absolute",
        action="store_true",
        help="Run and gate only ref B, with no A side. The run fails when a scenario's pass rate is below --min-pass-rate.",
    )
    add(
        "--min-pass-rate",
        type=float,
        metavar="RATE",
        help="Lowest pass rate per scenario and agent that an --absolute run accepts, above 0 and at most 1 (default: 1). A run without --repeats runs each scenario once, so pass --repeats for a rate below 1 to differ from 1.",
    )
    add(
        "--overlays",
        action="store_true",
        help="Install every configured overlay (default: only the core tools and the overlays that set up an agent's model provider).",
    )
    add(
        "--overlay",
        action="append",
        metavar="NAME",
        help="Install this configured overlay. Repeatable.",
    )
    add(
        "-j",
        "--jobs",
        type=int,
        metavar="N",
        help="Parallel cells (default: [benchmark] jobs in config.toml, else 4).",
    )
    add(
        "--scenario",
        action="append",
        metavar="ID",
        help="Run only this scenario. Repeatable.",
    )
    add(
        "--fail-fast",
        action="store_true",
        help="Stop the whole run at the first setup error (auth, disk full, agent crash, harness error). Skip the rest of a side's repeats of a scenario once its first N runs fail the same check.",
    )
    add(
        "--fail-fast-after",
        type=int,
        metavar="N",
        help="With --fail-fast, runs that must fail the same check before the rest are skipped (default: 3).",
    )
    add(
        "--no-os-sandbox",
        dest="os_sandbox",
        action="store_false",
        help="Run without the OS sandbox.",
    )
    add(
        "--judge",
        choices=("auto", *AGENTS),
        help="Harness for judge checks (default: auto, pi if on PATH, else claude).",
    )
