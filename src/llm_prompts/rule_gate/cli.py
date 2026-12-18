"""``fai-prompts rule-gate RULE CASES``: run the rule gate and return its exit code."""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
from typing import TYPE_CHECKING

from . import SYSTEM, Runner, load_cases, run_gate

if TYPE_CHECKING:
    import argparse

TIMEOUT_S = 300


def model_runner(harness: str = "auto") -> Runner:
    """Return a runner that asks the cheap judge model of the chosen harness."""
    from llm_prompts.benchmark.agents import AGENTS
    from llm_prompts.benchmark.scenarios.checks.judge import (
        judge_harness,
        require_judge,
    )

    require_judge(harness)
    agent = AGENTS[judge_harness(harness)]
    model = str(agent.judge_model)

    def run(rule: str, case_input: str) -> str:
        with tempfile.TemporaryDirectory() as cwd:
            done = subprocess.run(
                [*agent.judge_argv(SYSTEM + rule), "--model", model],
                input=f"Case:\n{case_input}\n",
                env=agent.judge_env(model, TIMEOUT_S),
                cwd=cwd,
                capture_output=True,
                text=True,
                check=False,
                timeout=TIMEOUT_S,
            )
        reply = agent.parse(((0.0, line) for line in done.stdout.splitlines()), 0.0)
        if done.returncode or reply.error:
            return f"agent failed: {reply.error or done.stderr.strip()[:200]}"
        return reply.final_text

    return run


def run_rule_gate(args: argparse.Namespace) -> int:
    """Run the gate for ``args.rule`` and ``args.cases``.

    Returns:
        0 on a pass, 1 on a fail and 2 when the inputs or model command are bad.
    """
    if args.agents < 1:
        print("--agents must be at least 1")
        return 2
    try:
        cases = load_cases(args.cases)
        rule = args.rule.read_text(encoding="utf-8")
        runner = model_runner(args.harness)
    except (OSError, ValueError, TypeError) as error:
        print(f"rule-gate: {error}")
        return 2
    except Exception as error:  # a missing harness or model
        print(f"rule-gate: {error}")
        return 2
    report = run_gate(rule, cases, runner, args.agents)
    print(report.render())
    return 0 if report.passed else 1


def add_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add the ``rule-gate`` command."""
    parser = subparsers.add_parser(
        "rule-gate",
        help=(
            "Have several cheap-model agents apply a rule to sample cases "
            "and report disagreements and unclear wording."
        ),
    )
    parser.add_argument(
        "rule", type=Path, help="The rule file. Each agent sees only its text."
    )
    parser.add_argument(
        "cases",
        type=Path,
        help="A JSON list of cases, each with a string id, input and expected result.",
    )
    parser.add_argument(
        "--agents", type=int, default=3, help="Agents per case. Defaults to 3."
    )
    from llm_prompts.benchmark.agents import AGENTS

    parser.add_argument(
        "--harness",
        choices=("auto", *AGENTS),
        default="auto",
        help="The command that runs the model. auto picks as the benchmark judge does.",
    )
    parser.set_defaults(usage_parser=parser)
