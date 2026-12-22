"""Each setting key a pi extension reads has a registered setting."""

from __future__ import annotations

from pathlib import Path
import re

from llm_prompts.config.settings import SETTINGS
from llm_prompts.pi.context_settings import PI_SETTINGS
from llm_prompts.pi.limits.settings_defaults import OTHER_SETTINGS, camel

EXTENSIONS = Path(__file__).parents[2] / "src/llm_prompts/prompts/pi/extensions"
CALL = re.compile(r"\b(?:installedLimit|installedSetting|settingDefault)\(\s*(?=(.*))")
KEY = re.compile(r'"([a-z][A-Za-z]*)"')
TERNARY = re.compile(r'\?\s*"([a-z][A-Za-z]*)"\s*:\s*"([a-z][A-Za-z]*)"')


def read_keys() -> set[str]:
    """Return each key an extension passes to a setting reader."""
    keys: set[str] = set()
    for path in EXTENSIONS.rglob("*.ts"):
        for line in path.read_text().splitlines():
            for match in CALL.finditer(line):
                if first := KEY.match(match.group(1)):
                    keys.add(first.group(1))
                keys.update(
                    key
                    for ternary in TERNARY.finditer(match.group(1))
                    for key in ternary.groups()
                )
    return keys


def test_setting_keys_read_by_extensions_are_registered() -> None:
    names = read_keys()
    registered = {f"{s.table}.{s.key}" for s in SETTINGS}
    mapped = {name for key, name in OTHER_SETTINGS.items() if key in registered}
    mapped |= {camel(key) for _, key, _, _ in PI_SETTINGS}
    limits = {"maxLive", "maxReaders", "maxWork", "afkMaxWork", "afkMaxPendingAsks"}
    assert limits <= names
    assert names <= mapped, names - mapped
