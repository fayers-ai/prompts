from llm_prompts.setup import _UPDATE_INSTRUCTION


def test_update_instruction_names_the_reapply_remedy() -> None:
    assert "rerun it without `--index`" in _UPDATE_INSTRUCTION
