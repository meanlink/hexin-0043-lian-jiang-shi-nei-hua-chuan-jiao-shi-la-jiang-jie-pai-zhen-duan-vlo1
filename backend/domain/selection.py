"""Roll-call rules: which single group gets the extra practice.

Two figures are compared, in order:

1. how many collected runs of the lesson had at least one early-catch stroke;
2. the longest streak of consecutive early-catch strokes inside one run.

The group that is strictly worse on either figure is picked.  If the number of
faulty runs is tied, the longer streak decides.  When both figures are tied (or
neither group had any early catch) nobody is picked, so the arrangement stays
empty.
"""

EARLY_CATCH = "early_catch"


def longest_streak(stroke_numbers):
    """Longest run of consecutive stroke numbers; never crosses a run."""
    best = current = 0
    previous = None
    for number in stroke_numbers:
        current = current + 1 if previous is not None and number == previous + 1 else 1
        best = max(best, current)
        previous = number
    return best


def choose(basis):
    """Return ``(crew_code, reason_code)`` from per-group figures."""
    if not basis:
        return None, "no_groups"
    top_runs = max(row["runs_with_early_catch"] for row in basis)
    if top_runs == 0:
        return None, "no_early_catch"
    leaders = [row for row in basis if row["runs_with_early_catch"] == top_runs]
    if len(leaders) == 1:
        return leaders[0]["crew_code"], "more_runs_with_early_catch"
    top_streak = max(row["longest_early_catch_streak"] for row in leaders)
    leaders = [row for row in leaders if row["longest_early_catch_streak"] == top_streak]
    if len(leaders) == 1:
        return leaders[0]["crew_code"], "longer_early_catch_streak"
    return None, "both_groups_tied"


def compare(basis):
    """The comparison block stored with the decision."""
    return {
        "primary": "runs_with_early_catch",
        "secondary": "longest_early_catch_streak_within_a_run",
        "values": [
            {
                "crew_code": row["crew_code"],
                "runs_with_early_catch": row["runs_with_early_catch"],
                "longest_early_catch_streak": row["longest_early_catch_streak"],
            }
            for row in basis
        ],
    }


def describe(basis, chosen, reason_code):
    """Human-readable explanation of the pick (Chinese, matching the console)."""
    if not basis:
        return "本课还没有登记任何一组，不安排加练。"
    figures = "；".join(
        f"{row['crew_code']} 有抢拍 {row['runs_with_early_catch']} 趟、"
        f"单趟最长连抢 {row['longest_early_catch_streak']} 桨"
        for row in basis
    )
    if chosen is None:
        if reason_code == "no_early_catch":
            return f"{figures}。两组本课都没有抢拍，不安排加练。"
        if reason_code == "both_groups_tied":
            return f"{figures}。两组有抢拍的趟数和单趟最长连抢桨数都相同，没有更严重的一组，不安排加练。"
        return f"{figures}。没有可比较的组，不安排加练。"
    target = next(row for row in basis if row["crew_code"] == chosen)
    rivals = [row for row in basis if row["crew_code"] != chosen]
    rival_runs = max((row["runs_with_early_catch"] for row in rivals), default=0)
    rival_streak = max((row["longest_early_catch_streak"] for row in rivals), default=0)
    if reason_code == "more_runs_with_early_catch":
        return (
            f"{figures}。{chosen} 有抢拍的趟数更多（{target['runs_with_early_catch']} 趟，"
            f"另一组 {rival_runs} 趟），因此选它加练。"
        )
    return (
        f"{figures}。两组有抢拍的趟数打平（各 {target['runs_with_early_catch']} 趟），"
        f"{chosen} 的单趟最长连抢 {target['longest_early_catch_streak']} 桨更严重"
        f"（另一组 {rival_streak} 桨），因此选它加练。"
    )
