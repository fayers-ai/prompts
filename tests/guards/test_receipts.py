import json
from pathlib import Path

import pytest

from llm_prompts.guards import receipts
from llm_prompts.guards.receipts import ReceiptStore


def test_the_store_keeps_only_the_latest_receipts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(receipts, "RECEIPTS_KEPT", 3)
    store = ReceiptStore(tmp_path / "receipts.json")
    for index in range(5):
        store.record(Path(f"/repo{index}"), str(index))
    store.record(Path("/repo2"), "again")
    assert list(json.loads((tmp_path / "receipts.json").read_text())) == [
        "/repo3",
        "/repo4",
        "/repo2",
    ]
