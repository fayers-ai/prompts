"""Tests for the issue priority score."""

from __future__ import annotations

import math

import pytest

from llm_prompts.issues.score import (
    BLOCK_STEP,
    SUB_SHARE,
    Facts,
    _raw,
    band,
    effort,
    effort_points,
    rank_key,
    score,
    top_kind,
)


def _value(*flags: str, **facts: object) -> float:
    return score(Facts(flags=frozenset(flags), effort="Low", **facts)).value  # type: ignore[arg-type]


def test_no_flags_scores_low() -> None:
    assert score(Facts(flags=frozenset())).band == "Low"


@pytest.mark.parametrize(
    ("kind", "weight"),
    [
        ("Harm", 100),
        ("Stops sessions", 90),
        ("Breaks feature", 70),
        ("User impacting", 60),
        ("Costly", 50),
        ("Slow", 40),
        ("Slows development", 40),
        ("Technical debt", 25),
    ],
)
def test_each_kind_alone_gives_its_weight(kind: str, weight: float) -> None:
    result = score(Facts(flags=frozenset({kind}), effort="Low"))
    assert result.raw == weight + 1
    assert result.value == round(100 * (1 - math.exp(-(weight + 1) / 100)), 1)


def test_only_the_top_kind_counts() -> None:
    assert score(Facts(frozenset({"Harm", "Costly"}), effort="Low")).raw == 101


def test_technical_debt_rejects_another_kind() -> None:
    with pytest.raises(ValueError, match="Technical debt"):
        score(Facts(flags=frozenset({"Technical debt", "Slow"})))


def test_every_session_and_rarely_used_exclude_each_other() -> None:
    with pytest.raises(ValueError, match="not both"):
        score(Facts(flags=frozenset({"Costly", "Every session", "Rarely used"})))


@pytest.mark.parametrize(
    ("flags", "raw"),
    [
        (("Costly", "Every session"), 75),
        (("Costly", "Rarely used"), 25),
        (("Costly", "No workaround"), 75),
        (("Costly", "Unproven"), 30),
        (("Costly", "Every session", "No workaround", "Unproven"), 67.5),
    ],
)
def test_modifiers_multiply_the_kind(flags: tuple[str, ...], raw: float) -> None:
    assert score(Facts(flags=frozenset(flags), effort="Low")).raw == pytest.approx(
        raw + 1
    )


def test_activity_adds_up_to_five() -> None:
    facts = Facts(
        flags=frozenset({"Costly"}),
        times_seen=99,
        age_days=999,
        comments=99,
        reactions=99,
        effort="Low",
    )
    assert score(facts).raw == 55


def test_activity_parts_fill_in_steps() -> None:
    facts = Facts(flags=frozenset({"Costly"}), age_days=15, comments=1, effort="Medium")
    assert score(facts).raw == pytest.approx((50 + 0.5 + 0.2) * 0.9)


@pytest.mark.parametrize(
    ("effort_band", "factor"),
    [("Low", 1), ("Medium", 0.9), ("High", 0.6), (None, 0.9)],
)
def test_effort_factor(effort_band: str | None, factor: float) -> None:
    facts = Facts(flags=frozenset({"Costly"}), effort=effort_band)
    expected = (50 + (effort_band == "Low")) * factor
    assert score(facts).raw == pytest.approx(expected)


def test_blocking_adds_ten_each_up_to_thirty_and_a_quarter_of_the_gap() -> None:
    facts = Facts(frozenset({"Costly"}), blocked_bases=(100, 20), effort="Medium")
    assert score(facts).raw == pytest.approx((50 + 20 + 12.5) * 0.9)
    many = Facts(frozenset({"Harm"}), blocked_bases=(1,) * 5, effort="Medium")
    assert score(many).raw == pytest.approx(130 * 0.9)


def test_blocked_by_an_open_issue_scores_seventy_percent() -> None:
    plain = Facts(frozenset({"Costly"}), effort="Medium")
    blocked = Facts(frozenset({"Costly"}), blocked_by_open=True, effort="Medium")
    assert score(blocked).raw == pytest.approx(score(plain).raw * 0.7)


def test_parent_and_child_pull_a_quarter_of_the_gap() -> None:
    facts = Facts(frozenset({"Costly"}), related_bases=(90, 10), effort="Medium")
    assert score(facts).raw == pytest.approx((50 + 10) * 0.9)


def test_parent_score_adds_a_quarter_of_the_other_sub_issues() -> None:
    result = score(Facts(frozenset(), child_values=(12.3, 40.1)))
    expected = _raw(40.1) + 0.25 * _raw(12.3)
    assert result.raw == pytest.approx(expected)


def test_many_small_sub_issues_at_most_double_the_top() -> None:
    result = score(Facts(frozenset(), child_values=(40.1,) + (20.0,) * 20))
    assert result.raw == pytest.approx(2 * _raw(40.1))
    assert SUB_SHARE * 20 * _raw(20.0) > _raw(40.1)


def test_flagged_parent_counts_its_sub_issues() -> None:
    alone = score(Facts(frozenset({"Slow"}), effort="Low"))
    withsubs = score(
        Facts(frozenset({"Slow"}), child_values=(60.0, 60.0), effort="Low")
    )
    assert withsubs.raw > alone.raw


def test_parent_own_deadline_raises_its_score() -> None:
    plain = score(Facts(frozenset(), child_values=(40.1,)))
    due = score(Facts(frozenset(), child_values=(40.1,), days_to_deadline=0))
    assert due.raw == pytest.approx(plain.raw + 30)


def test_value_has_one_decimal() -> None:
    assert _value("Costly") == 40.0


@pytest.mark.parametrize(
    ("value", "name"),
    [
        (55.1, "Urgent"),
        (55.0, "High"),
        (39.3, "High"),
        (39.2, "Medium"),
        (22.1, "Medium"),
        (22.0, "Low"),
    ],
)
def test_band_boundaries(value: float, name: str) -> None:
    assert band(value) == name


def test_rank_key_orders_by_value_then_effort_then_age_then_number() -> None:
    keys = [
        rank_key(40, "High", 5, 1),
        rank_key(40, "Low", 5, 3),
        rank_key(40, "Low", 9, 4),
        rank_key(40, "Low", 9, 2),
        rank_key(50, "High", 1, 9),
    ]
    assert sorted(range(5), key=keys.__getitem__) == [4, 3, 2, 1, 0]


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


def test_two_medium_sub_issues_make_a_high_parent() -> None:
    assert _effort(None, subs=("Medium", "Medium")) == "High"


def test_two_low_sub_issues_make_a_medium_parent() -> None:
    assert _effort(None, subs=("Low", "Low")) == "Medium"


@pytest.mark.parametrize(
    ("days", "bonus"),
    [(None, 0), (31, 0), (30, 0), (15, 15), (0, 30), (-5, 30)],
)
def test_deadline_bonus_scales_up_to_the_day(days: int | None, bonus: float) -> None:
    facts = Facts(flags=frozenset({"Costly"}), effort="Low", days_to_deadline=days)
    assert score(facts).raw == 51 + bonus


def test_effort_points_is_the_number_behind_the_band() -> None:
    facts = Facts(frozenset(), lines=40, effort_flags=frozenset())
    assert effort_points(facts) >= 0
    assert effort(facts) in ("Low", "Medium", "High")


def test_blocking_pull_is_measured_against_the_parent_sub_raw() -> None:
    subs = (60.0,)
    blocked = _raw(40.0)
    plain = score(Facts(frozenset(), child_values=subs, blocked_bases=(blocked,)))
    expected = _raw(60.0) + BLOCK_STEP
    assert plain.raw == pytest.approx(expected)
