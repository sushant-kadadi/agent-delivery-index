"""Temporary: which job names does CI use across the 120 days? Prints names only, never results."""

import json, sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from adi.collect import _token
from adi.osgap import fetch_checks, list_runs, match_job, read_pairs, workflow_files

quiet = lambda *a: None
token = _token()
for repo, suites in read_pairs("os_pairs.json").items():
    for day in ("2026-09-16", "2026-10-14", "2026-11-11", "2026-12-09"):
        start = datetime.fromisoformat(day).replace(hour=12, tzinfo=timezone.utc)
        out = {"repo": repo, "day": day}
        try:
            for f in workflow_files(suites):
                runs = list_runs(
                    repo, f, "pull_request", start, start + timedelta(hours=36), token, log=quiet
                )
                checks = fetch_checks([r["suite_id"] for r in runs[:12]], token, log=quiet)
                names = {c["name"] for found in checks.values() for c in found}
                hit = {
                    s: sorted(n for n in names if (m := match_job(n, suites)) and m[1] == s)
                    for s in ("linux", "windows", "macos")
                }
                both = sum(
                    1
                    for found in checks.values()
                    if len({m[1] for c in found if (m := match_job(c["name"], suites))}) > 1
                )
                out[f] = {
                    "runs": len(runs),
                    "read": len(checks),
                    "with_pair": both,
                    **{s: [len(v), v[:3]] for s, v in hit.items() if v},
                    "other": sorted(n for n in names if not match_job(n, suites))[:14],
                }
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"[:200]
        print("NAMES " + json.dumps(out), flush=True)
