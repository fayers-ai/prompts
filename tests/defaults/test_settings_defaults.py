"""Pi extensions and fai hooks read setting defaults from the generated file."""

import json
from pathlib import Path
import re

import pytest

from llm_prompts.pi.fork_limits import claude_watchers_json, fork_limits_json
from llm_prompts.pi.limits.settings_defaults import DEFAULTS_FILE, defaults_json

DEFAULTS = json.loads(defaults_json())
PROMPTS = Path(__file__).parents[2] / "src/llm_prompts/prompts"
SOURCES = [
    *(PROMPTS / "pi/extensions").rglob("*.ts"),
    *(PROMPTS / "claude-code/mods/fai/hooks").rglob("*.js"),
    PROMPTS / "shared/skills/retrospective/extract_signals.py",
]
NUMBER = re.compile(
    r"^\s*(?:(?:export\s+)?(?:const|let)\s+)?(\w+)\s*(?::\s*number\s*)?=\s*(-?[\d_]+(?:\.\d+)?)\s*[;,]?\s*$",
    re.MULTILINE,
)
NUMBER_LIST = re.compile(r"\b(?:const|let)\s+(\w+)\s*=\s*([\d_.]+)\s*,")
CALL = (
    r"(installedOr|installedValue|installedLimit)(?:<[^>]*>)?"
    r"\(\s*[\"'](\w+)[\"']\s*(?:,\s*([^,)]+))?"
)
LITERAL = r"\s*(?:-?[\d_.]+|true|false|null|\"[^\"]*\"|'[^']*'|\[[^\]]*\])"
READERS = ("installedSetting", "settingDefault")
ALLOWED = {
    # max_live has no entry in settings.py
    "DEFAULT_MAX_LIVE",
}


def names_default(name: str, key: str) -> bool:
    """Return whether constant ``name`` reads like the setting ``key``."""
    flat = name.lower().replace("_", "").removeprefix("default")
    return len(flat) > 3 and (flat in key.lower() or key.lower() in flat)


def hardcodes(text: str, keys: set[str]) -> list[str]:
    """Return each place ``text`` writes a default that settings.py holds."""
    found = []
    for name, value in [*NUMBER.findall(text), *NUMBER_LIST.findall(text)]:
        number = float(value.replace("_", ""))
        if name not in ALLOWED and any(
            names_default(name, key)
            and not isinstance(DEFAULTS[key], bool | list | str)
            and DEFAULTS[key] == number
            for key in keys
        ):
            found.append(f"{name} = {value}")
    for match in re.finditer(CALL, text):
        func, key, fallback = match.groups()
        if key not in keys:
            continue
        rest = text[match.end() : match.end() + 80]
        if func == "installedOr" or (
            func == "installedLimit" and not any(f in (fallback or "") for f in READERS)
        ):
            found.append(f"{func}({key!r})")
        elif func == "installedValue" and re.match(
            rf"[^)]*\)\s*(?:\?\?|\|\|){LITERAL}", rest + ")"
        ):
            found.append(f"{func}({key!r}) fallback")
    return found


PROBES = [
    "const TRIM_STEP = 20_000;",
    'const t = installedValue("trimStepTokens") ?? 20000;',
    'const t = installedValue("trimStepTokens") || 20000;',
    "const AFK_TARGET_FORKS = 10;",
    'installedOr<number>("maxLoadPerCore", 1.5)',
    'installedOr("collapseTurns", false)',
    'installedLimit("maxReaders", 10, dir)',
    "MISS_TOKENS = 20_000",
    "const DEFAULT_MAX_READERS = 10, X = 1;",
]


@pytest.mark.parametrize("probe", PROBES)
def test_scan_flags_a_hardcoded_default(probe: str) -> None:
    assert hardcodes(probe, set(DEFAULTS))


def test_scan_accepts_installed_setting() -> None:
    text = (
        'installedSetting("trimStepTokens");'
        ' installedLimit("maxWork", settingDefault("maxWork"), d)'
    )
    assert not hardcodes(text, set(DEFAULTS))


def test_defaults_file_matches_settings() -> None:
    assert DEFAULTS_FILE.read_text() == defaults_json(), (
        "regenerate with: uv run python -m llm_prompts.pi.limits.settings_defaults"
    )


def test_every_default_is_a_forks_json_key() -> None:
    written = set(json.loads(fork_limits_json()))
    assert {key for key, value in DEFAULTS.items() if value} <= written


def test_no_extension_or_hook_hardcodes_a_default() -> None:
    keys = set(DEFAULTS)
    found = {
        path.name: hits
        for path in SOURCES
        if (hits := hardcodes(path.read_text(), keys))
    }
    assert not found, (
        f"read these through installedSetting, defined in settings.py only: {found}"
    )


def test_cache_miss_hook_gets_its_threshold_from_watchers_json() -> None:
    default = json.loads(defaults_json())["cacheMissTokens"]
    assert json.loads(claude_watchers_json())["cacheMissTokens"] == default
