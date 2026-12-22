"""The ``watch`` command parser."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import argparse


def _add_watch_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    """Add the ``watch`` command with one subcommand per watch source."""
    from llm_prompts.watch.core.condition import takes
    from llm_prompts.watch.core.registry import sources

    watch_parser = subparsers.add_parser(
        "watch",
        help="Wait until a condition holds on a PR or command, then exit.",
    )
    source_parsers = watch_parser.add_subparsers(dest="source", required=True)
    serve_parser = source_parsers.add_parser(
        "serve",
        help="Read add and remove ops as JSON lines on stdin, poll all sources in one loop and print each match as a JSON line tagged with its id.",
    )
    serve_parser.add_argument(
        "--interval", type=float, help="Seconds between polls (default 30)."
    )
    for name, source in sources().items():
        source_parser = source_parsers.add_parser(
            name,
            help=f"Aliases for --until: {', '.join(source.aliases)}.",
        )
        source.add_arguments(source_parser)
        source_parser.add_argument(
            "--until",
            action="append",
            required=True,
            help=" ".join(
                [
                    "Stop when field=value or changed:field holds, label=GLOB (gh-pr, gh-issue) matches a label, or an alias does. Repeat to stop on any.",
                    *(
                        [f"Aliases: {', '.join(source.aliases)}."]
                        if source.aliases
                        else []
                    ),
                    *(
                        f"{takes(field, values)}."
                        for field, values in getattr(source, "values", {}).items()
                    ),
                ]
            ),
        )
        source_parser.add_argument(
            "--interval",
            type=float,
            help=f"Seconds between polls (default {source.default_interval:g}).",
        )
        source_parser.add_argument(
            "--all",
            action="store_true",
            help="With several targets, wait until every one matches. Default is any.",
        )
        source_parser.add_argument(
            "--timeout", type=float, help="Exit 124 after this many seconds."
        )
        source_parser.add_argument(
            "--follow",
            action="store_true",
            help="Print each match, then keep watching from the new state until the timeout or a terminal state.",
        )
        source_parser.add_argument(
            "--json",
            action="store_true",
            help="Print each match and timeout as one JSON object per line, with source, condition and fields.",
        )
