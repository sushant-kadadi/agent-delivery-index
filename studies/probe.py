"""Temporary: compare the bulk query with the per-run endpoint. Counts only."""

import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

from adi import osgap as o

repo, wf = sys.argv[1:]
tok = o._token()
now = datetime.now(timezone.utc)
seen = {}
real = o._get


def get(url, token):
    d = real(url, token)
    for r in d.get("workflow_runs", []):
        seen[r["check_suite_node_id"]] = r
    return d


runs = o.list_runs(repo, wf, "pull_request", now - timedelta(days=3), now, tok, get)[:90]
ids = [r["suite_id"] for r in runs]
got = o.fetch_checks(ids, tok)
single = {}
kinds = Counter()
shown = 0
for i in ids:
    n = len(got[i]) if i in got else None
    k = "missing" if n is None else "empty" if n == 0 else "ok"
    r = seen[i]
    waiting = r["conclusion"] == "action_required"
    rest = None
    if shown < 25:
        rest = real(f"{o.REST}/repos/{repo}/actions/runs/{r['id']}/jobs?filter=all&per_page=1", tok)[
            "total_count"
        ]
        alone = o.fetch_checks([i], tok).get(i)
        shown += 1
        print(
            f"{k:8} bulk={n} alone={None if alone is None else len(alone)} rest={rest} waiting={waiting} attempt={r['run_attempt']} age_h={(now - o.parse_ts(r['created_at'])).total_seconds() / 3600:.0f}"
        )
    kinds[(k, "waiting" if waiting else "normal")] += 1
print(dict(kinds))
