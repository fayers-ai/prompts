#!/usr/bin/env python3
"""A fake ``just`` for hosts without it, running a justfile's shell-line recipes."""

import pathlib
import re
import subprocess
import sys

HEADER = re.compile(r"^([\w-]+)((?: [\w-]+)*):\s*$")


def recipes() -> dict[str, tuple[list[str], list[str]]]:
    found: dict[str, tuple[list[str], list[str]]] = {}
    current: list[str] = []
    for line in pathlib.Path("justfile").read_text(encoding="utf-8").splitlines():
        header = HEADER.match(line)
        if header:
            current = []
            found[header.group(1)] = (header.group(2).split(), current)
        elif line.startswith("    "):
            current.append(line.strip())
    return found


def main(argv: list[str]) -> int:
    found = recipes()
    if argv == ["--summary"]:
        print(" ".join(found))
        return 0
    name, *values = argv or [next(iter(found))]
    parameters, body = found[name]
    for text in body:
        command = text.removeprefix("@")
        for parameter, value in zip(parameters, values, strict=True):
            command = command.replace("{{" + parameter + "}}", value)
        code = subprocess.run(command, shell=True, check=False).returncode
        if code:
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
