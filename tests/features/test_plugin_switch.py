"""Tests for the plugin switch file in a frontend's source folder."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts.frontends import source_dir
from llm_prompts.render.core.features import build_features

if TYPE_CHECKING:
    from pathlib import Path


def _plugin_root(root: Path, switch: str) -> None:
    folder = source_dir(root, Pi)
    (folder / "extensions").mkdir(parents=True)
    (folder / "extensions" / "demo.ts").write_text(
        "// Demo.\n// Tools: demo_tool\n// Commands: /demo\n"
        "// Features: demo-feature\n",
        encoding="utf-8",
    )
    (folder / "plugin.json").write_text(
        json.dumps({"switch": switch}), encoding="utf-8"
    )


def test_plugin_is_on_while_its_switch_setting_is_on(
    tmp_path: Path, isolated_config_dir: Path
) -> None:
    _plugin_root(tmp_path, "mods.enabled")
    (isolated_config_dir / "config.toml").write_text(
        "[mods]\nenabled = true\n", encoding="utf-8"
    )

    features = build_features(Pi, [tmp_path])

    assert features["plugin_on"] is True
    assert "demo_tool" in features["tools"]
    assert "/demo" in features["commands"]
    assert "demo-feature" in features["features"]


def test_plugin_off_empties_its_items_and_keeps_the_guard_feature(
    tmp_path: Path, isolated_config_dir: Path
) -> None:
    _plugin_root(tmp_path, "mods.enabled")
    (isolated_config_dir / "config.toml").write_text(
        "[mods]\nenabled = false\n", encoding="utf-8"
    )

    features = build_features(Pi, [tmp_path])

    assert features["plugin_on"] is False
    assert features["tools"] == {}
    assert features["commands"] == {}
    assert "demo-feature" not in features["features"]
    assert "guards" in features["features"]
