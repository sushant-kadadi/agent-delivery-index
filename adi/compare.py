"""Compare agent PRs with comparable human PRs.

Agents get different work than people: more small fixes and docs changes. A
plain comparison of averages mixes up "who wrote it" with "what kind of change
it was". So each agent PR is compared only with human PRs from the same project
that have the same size band and change type, and touch the same top-level
directory when possible (coarsened exact matching). The effect reported is the
average difference over matched agent PRs, i.e. "how would this agent change
have turned out if a person had written a comparable one".

Uncertainty comes from leaving out one project at a time and seeing how far the
answer moves (see ``_between_projects_interval``). That is deliberately
conservative: it asks how much the answer would change with a different set of
projects, not just different PRs.

That is impossible with one or two projects, or when one project supplies most
of the agent PRs. The interval then comes from the PRs inside the projects (see
``_within_project_interval``). It answers a narrower question: how much could
this number move by chance, here?
"""

from __future__ import annotations

import math
from collections import defaultdict
from functools import cache

from .attribution import at_least

OUTCOMES = [
    ("merged_30d", "Merged within 30 days", "rate"),
    ("rework_14d", "Rework within 14 days", "rate"),
    ("rework_linked_14d", "Fix that cites the PR, within 14 days", "rate"),
    ("reverted_30d", "Reverted within 30 days", "rate"),
    ("review_rounds", "Review rounds before merge", "count"),
    ("log_hours_to_merge", "Time from open to merge", "log"),
]
RATES = {key for key, _, kind in OUTCOMES if kind == "rate"}
FINE = ("repo", "size", "type", "area")
COARSE = ("repo", "size", "type")
MIN_AGENT_PRS = 20  # pre-registered in HYPOTHESES.md
MIN_PROJECTS = 3  # fewer than this and the interval is built from PRs inside the projects
MIN_EFFECTIVE_PROJECTS = 2  # the same, when unequal sizes leave the weight of fewer equal projects than this
MIN_CASES = 5  # a rate needs at least this many PRs with and without the outcome to get an interval
MIN_CELL = 10  # human PRs needed to use a group's own spread instead of the pooled one
MIN_AGENT_ROW = 100  # agents with fewer labeled PRs are not broken out separately


def eligible_repos(rows: list[dict], minimum: int = MIN_AGENT_PRS) -> set[str]:
    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        if r["group"] == "agent":
            counts[r["repo"]] += 1
    return {repo for repo, n in counts.items() if n >= minimum}


def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


@cache
def _t95(df: float) -> float:
    """How many standard errors a 95% margin needs: Student's t, 12.7 at 1 degree of freedom, 1.96 at many."""
    scale = 2 * math.exp(math.lgamma((df + 1) / 2) - math.lgamma(df / 2)) / math.sqrt(math.pi)
    # With x = sqrt(df) * tan(angle), the density becomes cos(angle) ** (df - 1). Add it up to 95%.
    steps = 20000
    width = math.pi / 2 / steps
    total = 0.0
    for i in range(steps):
        part = scale * width * math.cos((i + 0.5) * width) ** (df - 1)
        if total + part >= 0.95:
            return math.sqrt(df) * math.tan((i + (0.95 - total) / part) * width)
        total += part
    raise ValueError(f"no 95% margin for {df} degrees of freedom")


def _effective_projects(per_repo: dict[str, list[float]]) -> float:
    """How many equally large projects would carry the same weight. One huge project counts as about 1."""
    n = sum(v[1] for v in per_repo.values())
    return n * n / sum(v[1] ** 2 for v in per_repo.values())


def _between_projects_interval(per_repo: dict[str, list[float]]):
    """95% margin for the matched effect from how much it depends on each project.

    Leave out each project in turn and see how far the effect moves (the jackknife). The more it
    moves, the wider the margin. Student's t then widens it further when few projects carry the
    weight, because the spread itself is uncertain. ``per_repo`` maps a project to
    [sum of differences, number of matched agent PRs, ...].

    Returns ``(low, high, note)`` like ``_within_project_interval``.
    """
    d = sum(v[0] for v in per_repo.values())
    n = sum(v[1] for v in per_repo.values())
    effect = d / n
    moves = [(d - v[0]) / (n - v[1]) - effect for v in per_repo.values()]
    error = math.sqrt(sum(m * m for m in moves))
    if error < 1e-12:
        return None, None, "no variation to measure"
    margin = _t95(round(_effective_projects(per_repo) - 1, 3)) * error
    return effect - margin, effect + margin, None


def _within_project_interval(diffs, agent_cells, humans_fine, is_rate, agent_values):
    """95% margin for the matched effect when there are too few projects to compare with each other.

    The effect is the mean of (agent PR - average of its matched human PRs), so its
    uncertainty has two parts: how much the agent PRs vary, and how much the human
    averages would vary. A human PR that serves as the comparison for many agent
    PRs counts for more. PRs are treated as independent of each other.

    Returns ``(low, high, note)``; low and high are None when there is too little to go on.
    """
    n = len(diffs)
    if n < 2:
        return None, None, "too few PRs for a margin of error"
    # How many agent PRs each human group serves, at both levels of matching.
    n_coarse: dict[tuple, int] = defaultdict(int)
    coarse_values: dict[tuple, list[float]] = defaultdict(list)
    for key, values in humans_fine.items():
        n_coarse[key[: len(COARSE)]] += len(values)
        coarse_values[key[: len(COARSE)]].extend(values)
    used = []  # (weight of each human PR, its values, its coarse group)
    for key, values in humans_fine.items():
        c = key[: len(COARSE)]
        w = agent_cells.get(key, 0) / len(values) + agent_cells.get(c, 0) / n_coarse[c]
        if w:
            used.append((w, values, c))

    if is_rate:
        seen = agent_values + [v for _, values, _ in used for v in values]
        if min(sum(seen), len(seen) - sum(seen)) < MIN_CASES:
            return None, None, "too few cases for a margin of error"

    def spread(values):
        m = _mean(values)
        return sum((v - m) ** 2 for v in values)

    groups = {c: coarse_values[c] for _, _, c in used}
    dof = sum(len(v) - 1 for v in groups.values())
    if dof < 1:
        return None, None, "too few human PRs for a margin of error"
    pooled = sum(spread(v) for v in groups.values()) / dof
    variance = {c: spread(v) / (len(v) - 1) if len(v) >= MIN_CELL else pooled for c, v in groups.items()}

    effect = _mean(diffs)
    agent_part = sum((d - effect) ** 2 for d in diffs) * n / (n - 1)
    human_part = sum(len(values) * w * w * variance[c] for w, values, c in used)
    margin = 1.96 * math.sqrt(agent_part + human_part) / n
    if margin == 0:
        return None, None, "no variation to measure"
    return effect - margin, effect + margin, None


def matched_effect(rows, outcome, agent_filter=None, repos=None):
    """Average effect on matched agent PRs, with a 95% interval."""
    agent_filter = agent_filter or (lambda r: True)
    use = [
        r
        for r in rows
        if r[outcome] is not None
        and r["group"] in ("agent", "human")
        and (repos is None or r["repo"] in repos)
    ]
    humans_fine: dict[tuple, list[float]] = defaultdict(list)
    humans_coarse: dict[tuple, list[float]] = defaultdict(list)
    for r in use:
        if r["group"] == "human":
            humans_fine[tuple(r[k] for k in FINE)].append(r[outcome])
            humans_coarse[tuple(r[k] for k in COARSE)].append(r[outcome])
    ref_fine = {k: _mean(v) for k, v in humans_fine.items()}
    ref_coarse = {k: _mean(v) for k, v in humans_coarse.items()}

    agents = [r for r in use if r["group"] == "agent" and agent_filter(r)]
    per_repo: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])  # diff sum, n, agent sum
    matched = 0
    diffs: list[float] = []
    agent_values: list[float] = []
    agent_cells: dict[tuple, int] = defaultdict(int)
    for r in agents:
        cell = tuple(r[k] for k in FINE)
        ref = ref_fine.get(cell)
        if ref is None:
            cell = tuple(r[k] for k in COARSE)
            ref = ref_coarse.get(cell)
        if ref is None:
            continue
        matched += 1
        diffs.append(r[outcome] - ref)
        agent_values.append(r[outcome])
        agent_cells[cell] += 1
        acc = per_repo[r["repo"]]
        acc[0] += r[outcome] - ref
        acc[1] += 1
        acc[2] += r[outcome]

    humans_all = [r[outcome] for r in use if r["group"] == "human"]
    agents_all = [r[outcome] for r in agents]
    naive = _mean(agents_all) - _mean(humans_all) if agents_all and humans_all else None
    result = {
        "outcome": outcome,
        "agent_prs": len(agents),
        "matched_agent_prs": matched,
        "human_prs": len(humans_all),
        "repos": len(per_repo),
        "naive_diff": naive,
        "effect": None,
        "ci_low": None,
        "ci_high": None,
        "ci_basis": None,  # "projects" or "prs": what the interval is built from
        "ci_note": None,  # why there is no interval, if there isn't one
        "agent_mean": None,
        "human_matched_mean": None,
    }
    if not matched:
        return result
    d = sum(v[0] for v in per_repo.values())
    n = sum(v[1] for v in per_repo.values())
    a = sum(v[2] for v in per_repo.values())
    result["effect"] = d / n
    result["agent_mean"] = a / n
    result["human_matched_mean"] = (a - d) / n

    if len(per_repo) >= MIN_PROJECTS and _effective_projects(per_repo) >= MIN_EFFECTIVE_PROJECTS:
        basis = "projects"
        seen = agent_values + humans_all
        if outcome in RATES and min(sum(seen), len(seen) - sum(seen)) < MIN_CASES:
            lo, hi, note = None, None, "too few cases for a margin of error"
        else:
            lo, hi, note = _between_projects_interval(per_repo)
    else:
        basis = "prs"
        lo, hi, note = _within_project_interval(
            diffs, agent_cells, humans_fine, outcome in RATES, agent_values
        )
    result.update(ci_low=lo, ci_high=hi, ci_note=note, ci_basis=None if lo is None else basis)
    return result


def summarize(rows: list[dict], cutoff_iso: str, expected: list[str] | None = None) -> dict:
    """All results for the report. ``expected`` lists the projects that should have data."""
    repos = eligible_repos(rows)
    collected = {r["repo"] for r in rows}
    agent_names = sorted({r["agent"] for r in rows if r["group"] == "agent" and r["repo"] in repos})

    def block(flt=None):
        return {o: matched_effect(rows, o, flt, repos) for o, _, _ in OUTCOMES}

    per_repo = defaultdict(lambda: {"agent": 0, "human": 0, "automation": 0, "agents": defaultdict(int)})
    for r in rows:
        pr = per_repo[r["repo"]]
        pr[r["group"]] += 1
        if r["group"] == "agent":
            pr["agents"][r["agent"]] += 1
    tiers = defaultdict(int)
    modes = defaultdict(int)
    for r in rows:
        if r["group"] == "agent":
            tiers[r["tier"]] += 1
            modes[r["mode"]] += 1

    return {
        "cutoff": cutoff_iso,
        "outcomes": [{"key": k, "label": lab, "kind": kind} for k, lab, kind in OUTCOMES],
        "included_repos": sorted(repos),
        "missing_repos": [r for r in expected or [] if r not in collected],
        "min_agent_prs": MIN_AGENT_PRS,
        "totals": {
            "prs": len(rows),
            "agent": sum(r["group"] == "agent" for r in rows),
            "human": sum(r["group"] == "human" for r in rows),
            "automation": sum(r["group"] == "automation" for r in rows),
            "by_tier": dict(tiers),
            "by_mode": dict(modes),
        },
        "all_agents": block(),
        "delegated": block(lambda r: r["mode"] == "delegated"),
        "assisted": block(lambda r: r["mode"] == "assisted"),
        "strong_labels_only": block(lambda r: at_least(r["tier"], "marker")),
        "by_agent": {
            name: block(lambda r, n=name: r["agent"] == n)
            for name in agent_names
            if sum(r["agent"] == name and r["repo"] in repos for r in rows) >= MIN_AGENT_ROW
        },
        "min_agent_row": MIN_AGENT_ROW,
        "per_repo": {
            repo: {
                **{k: v for k, v in d.items() if k != "agents"},
                "agents": dict(d["agents"]),
                "included": repo in repos,
            }
            for repo, d in sorted(per_repo.items())
        },
    }


def describe(effect: dict, kind: str) -> str:
    """Plain-language number for one effect, e.g. '+3.1 pts' or '1.4x'."""
    e = effect.get("effect")
    if e is None:
        return "not enough data"
    if kind == "rate":
        return f"{e * 100:+.1f} pts"
    if kind == "log":
        return f"{math.exp(e):.2f}x"
    return f"{e:+.2f}"
