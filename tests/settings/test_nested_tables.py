"""Tests for reading and saving the settings in a tool's nested tables."""

from __future__ import annotations

from pydantic import BaseModel, Field
import tomlkit

from llm_prompts.config.tool_settings import scalar_settings, value_text


def test_a_dotted_table_name_is_saved_as_one_quoted_table() -> None:
    schema = {
        "properties": {
            "a.b": {"properties": {"keep": {"type": "integer", "default": 1}}}
        }
    }
    doc = tomlkit.document()
    setting = scalar_settings(schema)[0]

    setting.put(doc, 9)

    assert (setting.name, tomlkit.dumps(doc)) == (
        '"a.b".keep',
        '["a.b"]\nkeep = 9\n',
    )
    assert setting.found({"a.b": {"keep": 9}}) == 9


class _Heavy(BaseModel):
    model: str = "opus"


class _Dream(BaseModel):
    keep: int = 5
    heavy: _Heavy = _Heavy()


class _Tuned(BaseModel):
    dream: _Dream = Field(default=_Dream(keep=8, heavy=_Heavy(model="haiku")))


def test_a_nested_setting_defaults_to_its_parent_table_default() -> None:
    assert [s.default for s in scalar_settings(_Tuned.model_json_schema())] == [
        8,
        "haiku",
    ]


def test_a_recursive_table_keeps_the_other_settings() -> None:
    node = {
        "properties": {
            "label": {"type": "string", "default": ""},
            "child": {"$ref": "#/$defs/Node"},
        }
    }
    schema = {
        "$defs": {"Node": node},
        "properties": {
            "enabled": {"type": "boolean", "default": False},
            "root": {"$ref": "#/$defs/Node"},
        },
    }

    assert [(s.name, s.editable) for s in scalar_settings(schema)] == [
        ("enabled", True),
        ("root.label", True),
        ("root.child", False),
    ]


def test_resetting_the_last_nested_setting_removes_its_empty_tables() -> None:
    doc = tomlkit.parse('enabled = true\n\n[dream.heavy]\nmodel = "x"\n')
    setting = scalar_settings(_Tuned.model_json_schema())[1]

    setting.put(doc, None)

    assert tomlkit.dumps(doc) == "enabled = true\n\n"


def test_a_value_in_the_place_of_a_table_marks_its_settings_invalid() -> None:
    setting = scalar_settings(_Tuned.model_json_schema())[0]

    assert value_text(setting, {"dream": 5}) == (
        "8 (default) (invalid: dream in the file is not a table)"
    )
