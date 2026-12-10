"""Block a gh write whose command text or named files hold a user-listed name."""

from __future__ import annotations

import codecs
from pathlib import Path
import re
import shlex
import stat
from typing import TYPE_CHECKING

from cline_hooks.handlers.search_scope import effective_cwd

from llm_prompts.guards.shell.nodes import HEREDOC_BODY

from .names import NamesFileError, listed_names, matched, name_pattern

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand

_WRITE_WORDS = frozenset({"create", "edit", "comment", "review", "api"})
_SPLIT = re.compile(r"""[\s'"`;|&<>()]+""")
_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})|\\(.)", re.DOTALL)
_MAX_PATH = 4096
_CHUNK = 1 << 20
_EXPANDS = re.compile(r"\$\(|`")
_FILE_FIX = "Remove it, or quote the delimiter of a heredoc that only names the file"


def _without_text_heredocs(command: str) -> str:
    """Return ``command`` without each heredoc body that runs no command."""

    def strip(found: re.Match[str]) -> str:
        body = found[0][found.end("rest") - found.start() :]
        if not (found["escape"] or found["quote"]) and _EXPANDS.search(body):
            return found[0]
        return found["op"] + found["rest"]

    return HEREDOC_BODY.sub(strip, command)


def _tokens(command: str) -> set[str]:
    """Return the shell-split words and the words split at quotes and operators."""
    try:
        shell = shlex.split(command)
    except ValueError:
        shell = []
    return {*shell, *filter(None, _SPLIT.split(command))}


def _decoded(text: str) -> str:
    """Return ``text`` with each unicode escape decoded and any other escape a space."""
    return _ESCAPE.sub(lambda found: chr(int(found[1], 16)) if found[1] else " ", text)


def _candidate_paths(token: str) -> set[str]:
    """Return each short suffix of ``token``, whole or cut at a `#` or a `,`."""
    paths = set()
    for start in range(len(token)):
        stops = [len(token)]
        stops += [token.find(mark, start) for mark in "#,"]
        for stop in stops:
            if stop >= 0 and 0 < stop - start <= _MAX_PATH:
                paths.add(token[start:stop])
    return paths


def _regular_files(tokens: set[str], cwd: str) -> list[str]:
    """Return each regular file a candidate path of a token names, once per inode."""
    seen: set[tuple[int, int]] = set()
    files = []
    for path in sorted({p for token in tokens for p in _candidate_paths(token)}):
        full = Path(cwd, path)
        try:
            info = full.stat()
        except (OSError, ValueError):
            continue
        if stat.S_ISREG(info.st_mode) and (info.st_dev, info.st_ino) not in seen:
            seen.add((info.st_dev, info.st_ino))
            files.append(str(full))
    return files


def _file_hit(
    path: str, pattern: re.Pattern[str], overlap: int
) -> re.Match[str] | None:
    """Return the first ``pattern`` match in the file at ``path``, read in chunks."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    tail = ""
    with Path(path).open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            text = tail + decoder.decode(chunk)
            if found := pattern.search(text):
                return found
            tail = text[-overlap:]
    return None


def _text_hit(
    command: str, tokens: set[str], names: list[tuple[str, Path]]
) -> re.Match[str] | None:
    """Return a name match in the command, a token or a decoded form of either.

    A token with one leading `-` also matches a name that follows other letters.
    """
    pattern = name_pattern(names)
    shorthand = name_pattern(names, left_boundary=False)
    texts = [command, *tokens]
    texts += [_decoded(text) for text in texts]
    for text in texts:
        if found := pattern.search(text):
            return found
    for token in tokens:
        if token.startswith("-") and not token.startswith("--"):
            for start in range(1, len(token)):
                if found := shorthand.match(token, start):
                    return found
    return None


def publish_block(
    command: str, commands: list[ParsedCommand], index: int, root: str
) -> str | None:
    """Return a block where a gh write's text or named file holds a listed name.

    The scan covers the whole shell line, each word and each regular file a
    suffix of a word names, skipping a heredoc body that runs no command. A
    file that cannot be read blocks.
    """
    cmd = commands[index]
    words = {cmd.name, *cmd.words}
    if "gh" not in words or not words & _WRITE_WORDS:
        return None
    try:
        names = listed_names()
    except NamesFileError as error:
        return str(error)
    if not names:
        return None
    tokens = _tokens(command)
    found = _text_hit(command, tokens, names)
    source, fix = "its text contains", "Remove it"
    if not found:
        pattern = name_pattern(names)
        overlap = max(len(name) for name, _ in names)
        cwd = effective_cwd(commands, index, root)
        for path in _regular_files(_tokens(_without_text_heredocs(command)), cwd):
            try:
                found = _file_hit(path, pattern, overlap)
            except OSError:
                return (
                    f"MUST NOT send this gh call: it names `{path}`, which this check"
                    f" cannot read. Use a readable file, then run the call again."
                )
            if found:
                source = f"it names `{path}`, whose text contains"
                fix = _FILE_FIX
                break
    if not found:
        return None
    name, listing = matched(names, found)
    return (
        f"MUST NOT send this gh call: {source} `{name}`, a name listed"
        f" in {listing}. {fix}, then run the call again."
    )
