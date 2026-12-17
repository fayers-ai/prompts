"""Tests for the issue priority score."""

from __future__ import annotations

import pytest

from llm_prompts.issues.score import Facts, band, effort, score, top_kind


def test_no_flags_scores_zero_and_low() -> None:
    result = score(Facts(flags=frozenset()))
    assert (result.raw, result.band) == (0, "Low")


@pytest.mark.parametrize(
    ("kind", "raw", "band"),
    [
        ("Harm", 100, "Urgent"),
        ("Stops sessions", 90, "Urgent"),
        ("Breaks feature", 70, "High"),
        ("Costly", 50, "High"),
        ("Slows merge flow", 30, "Medium"),
    ],
)
def test_each_kind_alone_gives_its_weight_and_band(
    kind: str, raw: float, band: str
) -> None:
    result = score(Facts(flags=frozenset({kind})))
    assert (result.raw, result.band) == (raw, band)


def test_extra_kinds_add_ten_each() -> None:
    kinds = frozenset({"Harm", "Costly", "Slows merge flow"})
    assert score(Facts(flags=kinds)).raw == 120


def test_every_session_and_no_workaround_multiply_by_one_and_a_half_each() -> None:
    both = frozenset({"Costly", "Every session", "No workaround"})
    assert score(Facts(flags=both)).raw == 112.5


def test_rarely_used_halves_the_base_before_the_bonuses() -> None:
    facts = Facts(flags=frozenset({"Costly", "Rarely used"}), open_pr=True)
    assert score(facts).raw == 45


def test_times_seen_adds_a_tenth_per_sighting_after_the_first() -> None:
    facts = Facts(flags=frozenset({"Costly"}), times_seen=4)
    assert score(facts).raw == pytest.approx(65)


@pytest.mark.parametrize(("seen", "raw"), [(11, 100), (50, 100), (0, 50), (-3, 50)])
def test_times_seen_multiplier_stays_between_one_and_two(seen: int, raw: float) -> None:
    facts = Facts(flags=frozenset({"Costly"}), times_seen=seen)
    assert score(facts).raw == raw


@pytest.mark.parametrize(
    ("extra", "bonus"),
    [
        ({"blocking_open": 2}, 20),
        ({"blocking_open": 7}, 30),
        ({"external": True}, 20),
        ({"open_pr": True}, 20),
    ],
)
def test_live_bonuses_add_after_the_multipliers(
    extra: dict[str, object], bonus: float
) -> None:
    flags = frozenset({"Costly", "Every session"})
    facts = Facts(flags=flags, times_seen=11, **extra)  # type: ignore[arg-type]
    assert score(facts).raw == 150 + bonus


def test_normalised_caps_at_one_while_raw_keeps_order() -> None:
    low = score(Facts(flags=frozenset({"Harm"}), external=True))
    high = score(Facts(flags=frozenset({"Harm", "Costly"}), external=True))
    assert (low.normalised, high.normalised) == (1.0, 1.0)
    assert high.raw > low.raw


@pytest.mark.parametrize(
    ("normalised", "name"),
    [
        (0.8, "Urgent"),
        (0.79, "High"),
        (0.5, "High"),
        (0.49, "Medium"),
        (0.25, "Medium"),
        (0.24, "Low"),
    ],
)
def test_band_boundaries(normalised: float, name: str) -> None:
    assert band(normalised) == name


def test_unknown_flag_raises() -> None:
    with pytest.raises(ValueError, match="Nope"):
        score(Facts(flags=frozenset({"Nope"})))


def test_top_kind_is_the_heaviest_kind() -> None:
    assert top_kind({"Costly", "Breaks feature", "Every session"}) == "Breaks feature"
    assert top_kind({"Every session"}) is None


def _effort(lines: int | None, *flags: str, subs: tuple[str, ...] = ()) -> str:
    return effort(
        Facts(frozenset(), lines=lines, effort_flags=frozenset(flags), sub_efforts=subs)
    )


@pytest.mark.parametrize(
    ("lines", "flags", "expected"),
    [
        (100, (), "Low"),
        (101, (), "Medium"),
        (400, (), "Medium"),
        (401, (), "High"),
        (50, ("Agent only",), "Low"),
        (50, ("Several areas",), "Medium"),
        (50, ("Several areas", "Design first"), "Medium"),
        (101, ("Several areas", "Design first"), "High"),
        (None, ("Open design",), "High"),
    ],
)
def test_effort_band_from_lines_and_flags(
    lines: int | None, flags: tuple[str, ...], expected: str
) -> None:
    assert _effort(lines, *flags) == expected


def test_effort_needs_lines_unless_open_design() -> None:
    with pytest.raises(ValueError, match="--lines"):
        _effort(None, "Agent only")


def test_effort_rejects_an_unknown_flag() -> None:
    with pytest.raises(ValueError, match="Nope"):
        _effort(10, "Nope")


def test_parent_effort_is_the_highest_open_sub_issue_effort() -> None:
    assert _effort(None, subs=("Low", "High", "Medium")) == "High"
