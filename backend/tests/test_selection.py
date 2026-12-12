"""Unit tests for the roll-call rules.

Run from ``backend/``:  python -m pytest tests -q
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from domain import selection


def figures(crew, runs, streak):
    return {
        "crew_code": crew,
        "runs_with_early_catch": runs,
        "longest_early_catch_streak": streak,
    }


def test_longest_streak_counts_consecutive_only():
    assert selection.longest_streak([]) == 0
    assert selection.longest_streak([3]) == 1
    assert selection.longest_streak([1, 2, 3]) == 3
    assert selection.longest_streak([1, 3, 4, 5]) == 3
    assert selection.longest_streak([2, 4, 6]) == 1


def test_more_faulty_runs_wins_even_with_short_streaks():
    basis = [figures("PINE", 4, 1), figures("ASH", 1, 3)]
    assert selection.choose(basis) == ("PINE", "more_runs_with_early_catch")
    reason = selection.describe(basis, "PINE", "more_runs_with_early_catch")
    assert "4" in reason and "1" in reason


def test_tied_runs_are_broken_by_longer_streak():
    basis = [figures("PINE", 1, 1), figures("ASH", 1, 3)]
    assert selection.choose(basis) == ("ASH", "longer_early_catch_streak")


def test_both_tied_leaves_arrangement_empty():
    basis = [figures("PINE", 2, 2), figures("ASH", 2, 2)]
    assert selection.choose(basis) == (None, "both_groups_tied")


def test_no_early_catch_leaves_arrangement_empty():
    basis = [figures("PINE", 0, 0), figures("ASH", 0, 0)]
    assert selection.choose(basis) == (None, "no_early_catch")
    assert "不安排加练" in selection.describe(basis, None, "no_early_catch")


def test_comparison_keeps_both_figures_for_both_groups():
    basis = [figures("PINE", 4, 1), figures("ASH", 1, 3)]
    comparison = selection.compare(basis)
    assert comparison["primary"] == "runs_with_early_catch"
    assert {row["crew_code"] for row in comparison["values"]} == {"PINE", "ASH"}
