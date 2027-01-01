"""How many projects does the OS gap study need? Repeats the table in HYPOTHESES-os-gap.md.

Simulated data only. It uses PR counts from the published index, never CI results.
Run from the repository root: ``python studies/os_gap_power.py``
"""

import json
import math
import random
from pathlib import Path

from adi.compare import _between_projects_interval

PROJECTS = [
    "microsoft/vscode",
    "dotnet/aspire",
    "biomejs/biome",
    "astral-sh/ruff",
    "zed-industries/zed",
    "cline/cline",
]
NEW_PROJECT = (200, 800)  # assumed agent and human PRs in each project still to be added
USABLE = 0.5  # assumed share of PRs with finished results on both systems
HUMAN_RATE, HUMAN_SPREAD = 0.06, 0.025  # assumed rate of OS-only breaks, and how much projects differ
RUNS = 3000


def study(sizes, gap, gap_spread, rng):
    """One simulated study: its 95% interval, with every project counting equally."""
    per_repo = {}
    for i, (agents, humans) in enumerate(sizes):
        n_agent, n_human = int(agents * USABLE), int(humans * USABLE)
        human = min(max(rng.gauss(HUMAN_RATE, HUMAN_SPREAD), 0.005), 0.3)
        agent = min(max(human + rng.gauss(gap, gap_spread), 0), 1)
        seen_agent = rng.gauss(agent, math.sqrt(agent * (1 - agent) / n_agent))
        seen_human = rng.gauss(human, math.sqrt(human * (1 - human) / n_human))
        per_repo[i] = [seen_agent - seen_human, 1]
    low, high, _ = _between_projects_interval(per_repo)
    return low, high


def main():
    counts = json.loads(Path("results/2026-12-28.json").read_text())["per_repo"]
    current = [(counts[r]["agent"], counts[r]["human"]) for r in PROJECTS]
    print(f"VS Code's share of agent PRs: {current[0][0] / sum(a for a, _ in current):.0%}")
    for total in (6, 15, 20):
        sizes = current + [NEW_PROJECT] * (total - len(current))
        for gap_spread in (0.02, 0.03):
            rng = random.Random(3)
            intervals = [study(sizes, 0.03, gap_spread, rng) for _ in range(RUNS)]
            found = sum(low > 0 for low, _ in intervals) / RUNS
            margin = sum(high - low for low, high in intervals) / RUNS / 2
            print(f"{total} projects, gap varies by {gap_spread * 100:.0f} pts: ", end="")
            print(f"detects a 3-point gap {found:.0%} of the time, margin ±{margin * 100:.1f} pts")


if __name__ == "__main__":
    main()
