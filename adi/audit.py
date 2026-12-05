"""Print a label audit: who opened PRs in each group, and samples per agent and tier.

Used to check attribution by hand before publishing. Prints to the console
(GitHub Actions log), not to the published site.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict

from .attribution import classify


def audit(prs: list[dict], samples: int = 4, seed: int = 1) -> str:
    rng = random.Random(seed)
    out: list[str] = []
    by_repo: dict[str, list[dict]] = defaultdict(list)
    for p in prs:
        by_repo[p["repo"]].append(p)
    for repo, items in sorted(by_repo.items()):
        groups: dict[str, Counter] = defaultdict(Counter)
        evidence: dict[tuple, Counter] = defaultdict(Counter)
        picks: dict[tuple, list] = defaultdict(list)
        for p in items:
            a = classify(p)
            groups[a.group][f"{p['author']}({p['author_type']})"] += 1
            if a.is_agent:
                key = (a.agent, a.tier)
                evidence[key][a.evidence] += 1
                picks[key].append((p, a))
        out.append(f"=== {repo}: {len(items)} PRs")
        for g in ("agent", "automation", "human"):
            top = ", ".join(f"{k} {v}" for k, v in groups[g].most_common(8))
            out.append(f"  {g:<10} {sum(groups[g].values()):>5}  top authors: {top}")
        for key in sorted(picks, key=lambda k: -len(picks[k])):
            agent, tier = key
            ev = "; ".join(f"{e!r} x{n}" for e, n in evidence[key].most_common(3))
            out.append(f"  [{agent}/{tier}] {len(picks[key])} PRs. evidence: {ev}")
            for p, _a in rng.sample(picks[key], min(samples, len(picks[key]))):
                out.append(
                    f"      {p['url']}  by {p['author']}  branch={p['head_ref'][:40]}  {p['title'][:70]!r}"
                )
    return "\n".join(out)
