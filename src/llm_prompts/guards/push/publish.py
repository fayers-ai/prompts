"""Block a gh call that publishes a listed internal name to a public GitHub repo."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
from typing import TYPE_CHECKING

from cline_hooks.core.plugin import HookResult
from cline_hooks.handlers.search_scope import effective_cwd

from .leak_names import GIT, _host, internal_names, matched_name, name_pattern

if TYPE_CHECKING:
    from cline_hooks.handlers.commands import ParsedCommand

PUBLIC_HOST = "github.com"
_PUBLISH = {
    ("issue", "create"),
    ("issue", "edit"),
    ("issue", "comment"),
    ("pr", "create"),
    ("pr", "edit"),
    ("pr", "comment"),
    ("pr", "review"),
    ("release", "create"),
}
_API_ENDPOINT = re.compile(r"(?:^|/)(?:issues|pulls|comments)(?:/|$)")
_API_VALUE_OPTIONS = {
    "-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header",
    "--input", "-q", "--jq", "-t", "--template", "--hostname", "-p", "--preview",
    "--cache",
}  # fmt: skip
_FIELDS = {"-f", "--raw-field", "-F", "--field"}


def _options(words: list[str]) -> list[tuple[str, str]]:
    """Return each ``--name value`` and ``--name=value`` pair in ``words``."""
    pairs = []
    for index, word in enumerate(words):
        name, equals, value = word.partition("=")
        if word.startswith("--") and equals:
            pairs.append((name, value))
        elif word.startswith("-") and index + 1 < len(words):
            pairs.append((word, words[index + 1]))
    return pairs


def _read(cwd: Path, name: str) -> str:
    """Return the text of file ``name`` under ``cwd``, or none if unreadable."""
    if name == "-":
        return ""
    try:
        return (cwd / name).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _origin_host(cwd: Path) -> str:
    """Return the host of the origin remote of the repo at ``cwd``."""
    result = subprocess.run(
        [GIT, "-C", str(cwd), "remote", "get-url", "origin"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    return _host(result.stdout.strip()) if result.returncode == 0 else ""


def _api_target(words: list[str], options: dict[str, str]) -> str | None:
    """Return the endpoint of a gh api write to issues or pulls, else None."""
    positional = (
        word
        for index, word in enumerate(words)
        if not word.startswith("-") and words[index - 1] not in _API_VALUE_OPTIONS
    )
    endpoint = next(positional, "")
    fields = _FIELDS & set(options) or any(o.split("=")[0] in _FIELDS for o in words)
    method = options.get("-X") or options.get("--method")
    method = method or ("POST" if fields else "GET")
    writes = method.upper() in {"POST", "PATCH"}
    return endpoint if writes and _API_ENDPOINT.search(endpoint) else None


def publish_block(words: list[str], cwd: str | Path) -> str | None:
    """Return a block where ``gh <words>`` publishes a listed name to a public repo.

    The text is every argument plus the files named by ``--body-file``, ``-F``
    or ``--input`` and each ``@file`` field value. Standard input can't be read.
    """
    if "--help" in words or "-h" in words:
        return None
    cwd = Path(cwd)
    pairs = _options(words)
    options = dict(pairs)
    texts = list(words)
    if words[:1] == ["api"]:
        if _api_target(words[1:], options) is None:
            return None
        host = options.get("--hostname", PUBLIC_HOST)
        files = [value for name, value in pairs if name == "--input"]
        fields = (value for name, value in pairs if name in _FIELDS)
        files += [v.partition("=")[2][1:] for v in fields if "=@" in v]
        label = next((w for w in words[1:] if _API_ENDPOINT.search(w)), "")
    elif tuple(words[:2]) in _PUBLISH:
        repo = options.get("-R") or options.get("--repo")
        prefix, nested, _ = (repo or "").rpartition("/")[0].rpartition("/")
        host = (prefix if nested else PUBLIC_HOST) if repo else _origin_host(cwd)
        files = [value for name, value in pairs if name in {"-F", "--body-file"}]
        label = repo or "origin"
    else:
        return None
    if host.lower() != PUBLIC_HOST or not (names := internal_names()):
        return None
    texts += [_read(cwd, name) for name in files]
    found = name_pattern(names).search("\n".join(texts))
    if not found:
        return None
    return (
        f"MUST NOT publish to the public repo `{label}`: the text contains"
        f" `{matched_name(names, found)}`, a listed internal name. Remove it, then"
        " run the call again."
    )


def publish_hook(commands: list[ParsedCommand], root: str) -> HookResult | None:
    """Return a block for the first gh call in ``commands`` that publishes a name."""
    sent = (
        publish_block(cmd.words, effective_cwd(commands, index, root))
        for index, cmd in enumerate(commands)
        if cmd.name == "gh"
    )
    block = next((text for text in sent if text), None)
    return HookResult(block=block) if block else None
