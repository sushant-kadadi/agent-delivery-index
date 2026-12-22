import random

import pytest

from adi.compare import _t95, matched_effect, summarize


def synth(seed=1, effect=0.10, repos=8):
    """Agents mostly do docs (low rework); within each stratum they add `effect` rework."""
    rng = random.Random(seed)
    rows = []
    base = {"docs": 0.02, "fix": 0.30, "feature": 0.20}
    for r in range(repos):
        repo = f"o/r{r}"
        for i in range(600):
            agent = rng.random() < 0.15
            if agent:
                typ = rng.choices(["docs", "fix", "feature"], [0.7, 0.2, 0.1])[0]
            else:
                typ = rng.choices(["docs", "fix", "feature"], [0.1, 0.45, 0.45])[0]
            p = base[typ] + (effect if agent else 0)
            rows.append(
                {
                    "repo": repo,
                    "number": i,
                    "group": "agent" if agent else "human",
                    "agent": "copilot" if agent else None,
                    "tier": "author" if agent else None,
                    "mode": "delegated" if agent else None,
                    "size": "s",
                    "type": typ,
                    "area": "src",
                    "rework_14d": int(rng.random() < p),
                    "rework_linked_14d": 0,
                    "merged_30d": 1,
                    "reverted_30d": 0,
                    "review_rounds": 1,
                    "log_hours_to_merge": 2.0,
                }
            )
    return rows


def test_matching_recovers_planted_effect_when_naive_is_misleading():
    rows = synth()
    e = matched_effect(rows, "rework_14d")
    assert abs(e["effect"] - 0.10) < 0.04
    assert e["naive_diff"] < 0.02  # naive comparison hides the effect
    assert e["ci_low"] < e["effect"] < e["ci_high"]
    assert e["ci_low"] > 0


def test_no_effect_interval_covers_zero():
    e = matched_effect(synth(seed=5, effect=0.0), "rework_14d")
    assert e["ci_low"] < 0 < e["ci_high"]


def test_summary_applies_minimum_and_breakdowns():
    rows = synth(repos=4)
    rows += [{**rows[0], "repo": "o/tiny", "number": 1}]
    s = summarize(rows, "2026-12-01T00:00:00+00:00")
    assert "o/tiny" not in s["included_repos"]
    assert s["per_repo"]["o/tiny"]["included"] is False
    assert "copilot" in s["by_agent"]
    assert s["all_agents"]["rework_14d"]["effect"] is not None


def test_headline_states_direction_and_verdict():
    from adi.report import headline, render

    s = summarize(synth(), "2026-12-01T00:00:00+00:00")
    h = headline(s)
    assert "more often" in h and "real increase" in h
    assert "Agent Delivery Index" in render(s)


def test_one_project_gets_an_interval_built_from_its_prs():
    e = matched_effect(synth(repos=1), "rework_14d")
    assert e["ci_basis"] == "prs"
    assert e["ci_low"] < e["effect"] < e["ci_high"]
    assert matched_effect(synth(repos=3), "rework_14d")["ci_basis"] == "projects"


def test_one_project_interval_is_right_about_95_percent_of_the_time():
    planted = 0.10
    hits = 0
    for seed in range(300):
        e = matched_effect(synth(seed=seed, effect=planted, repos=1), "rework_14d")
        hits += e["ci_low"] <= planted <= e["ci_high"]
    assert hits / 300 > 0.92


def test_one_project_interval_narrows_with_more_prs():
    def width(rows):
        e = matched_effect(rows, "rework_14d")
        return e["ci_high"] - e["ci_low"]

    big = [{**r, "repo": "o/one"} for r in synth(repos=8)]
    assert width(big) < 0.6 * width(synth(repos=1))


def test_no_interval_when_the_outcome_almost_never_happens():
    rows = synth(repos=1)
    for i, r in enumerate(rows):
        r["reverted_30d"] = int(i < 3)
    e = matched_effect(rows, "reverted_30d")
    assert e["ci_low"] is None and "too few cases" in e["ci_note"]


def test_one_project_report_says_it_covers_one_project():
    from adi.report import headline, render

    s = summarize(synth(repos=1), "2026-12-01T00:00:00+00:00")
    assert headline(s).endswith("This covers 1 project only.")
    page = render(s)
    assert "(1 project only)" in page and "says nothing about other projects" in page


def test_missing_projects_are_named_at_the_top_of_the_report():
    from adi.report import render

    rows = synth(repos=4)
    s = summarize(rows, "2026-12-01T00:00:00+00:00", expected=["o/r0", "o/r1", "o/r2", "o/r3", "o/gone"])
    assert s["missing_repos"] == ["o/gone"]
    page = render(s)
    assert page.index("Incomplete run: no data for o/gone") < page.index("<p class=headline>")

    complete = summarize(rows, "2026-12-01T00:00:00+00:00", expected=["o/r0", "o/r1", "o/r2", "o/r3"])
    assert complete["missing_repos"] == [] and "Incomplete run" not in render(complete)


def test_no_interval_when_nothing_varies():
    e = matched_effect(synth(repos=1), "review_rounds")
    assert e["ci_low"] is None and e["ci_note"] == "no variation to measure"


def test_published_csv_has_every_outcome_and_grouping():
    from adi.compare import OUTCOMES
    from adi.report import CSV_FIELDS

    assert {key for key, _, _ in OUTCOMES} | {"group", "agent", "tier", "mode"} <= set(CSV_FIELDS)


@pytest.mark.parametrize("df, expected", [(1, 12.706), (2, 4.303), (5, 2.571), (10, 2.228), (100, 1.984)])
def test_t95_matches_the_published_table(df, expected):
    assert _t95(df) == pytest.approx(expected, abs=0.001)


def _projects(rng, sizes, spread):
    """Projects whose true agent gaps differ around 0 by ``spread``. ``sizes``: (agent PRs, human PRs)."""
    rows = []
    for i, (agents, humans) in enumerate(sizes):
        base, gap = rng.uniform(0.25, 0.6), rng.gauss(0, spread)
        for group, n in (("agent", agents), ("human", humans)):
            rate = base + (gap if group == "agent" else 0)
            cell = {"repo": f"o/{i}", "size": "s", "type": "fix", "area": "src", "group": group}
            rows += [{**cell, "rework_14d": int(rng.random() < rate)} for _ in range(n)]
    return rows


@pytest.mark.parametrize(
    "sizes", [[(60, 120)] * 3, [(60, 120)] * 8, [(200, 300), (100, 200), (80, 150), (50, 100)]]
)
def test_intervals_hold_the_true_value(sizes):
    """The old bootstrap held it about 64% of the time with 3 projects."""
    rng = random.Random(1)
    results = [matched_effect(_projects(rng, sizes, 0.03), "rework_14d") for _ in range(200)]
    held = [r["ci_low"] <= 0 <= r["ci_high"] for r in results]
    assert sum(held) / len(held) >= 0.92


def test_one_dominant_project_uses_the_prs_inside():
    rows = _projects(random.Random(2), [(900, 900), (25, 200), (25, 200)], 0)
    e = matched_effect(rows, "rework_14d")
    assert e["repos"] == 3 and e["ci_basis"] == "prs"


def test_no_interval_when_almost_nothing_happened():
    """Three projects without a single revert used to show a certain-looking 0.0 to 0.0."""
    e = matched_effect(synth(repos=4), "reverted_30d")
    assert e["effect"] == 0 and e["ci_low"] is None and "too few cases" in e["ci_note"]
