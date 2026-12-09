"""An argument parser that reports an unknown argument from its subcommand."""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence


class SubcommandErrorParser(argparse.ArgumentParser):
    """Report an unknown argument with the usage of the subcommand it follows."""

    _top_level = False

    def parse_args(  # type: ignore[override]
        self,
        args: Sequence[str] | None = None,
        namespace: argparse.Namespace | None = None,
    ) -> argparse.Namespace:
        """Parse as the top-level parser, which reports only its own unknowns.

        Returns:
            The parsed arguments.
        """
        self._top_level = True
        return super().parse_args(args, namespace)

    def parse_known_args(  # type: ignore[override]
        self,
        args: Sequence[str] | None = None,
        namespace: argparse.Namespace | None = None,
    ) -> tuple[argparse.Namespace, list[str]]:
        """Parse, exiting with this parser's usage on an unknown argument.

        Returns:
            The parsed arguments and the top-level parser's unknown arguments.
        """
        parsed, extras = super().parse_known_args(args, namespace)
        if extras and not self._top_level:
            self.error(f"unrecognized arguments: {' '.join(extras)}")
        return parsed, extras
