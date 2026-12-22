"""Command line: ``adi collect`` fetches one project, ``adi analyze`` builds the report."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from .audit import audit
from .collect import fetch_repo, read_jsonl, write_jsonl
from .compare import describe, summarize
from .outcomes import build_rows
from .report import _fmt_ci, missing_note, write_site


def _collect(args) -> int:
    prs = fetch_repo(args.repo, days=args.days, max_prs=args.max_prs)
    out = Path(args.out or f"data/raw/{args.repo.replace('/', '__')}.jsonl")
    write_jsonl(prs, out)
    print(f"{args.repo}: {len(prs)} PRs -> {out}")
    return 0


def read_projects(path: str | Path) -> list[str]:
    """Project names from a repos.txt file: one owner/name per line, # for comments."""
    lines = (line.strip() for line in Path(path).read_text().splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def _analyze(args) -> int:
    cutoff = (
        datetime.fromisoformat(args.cutoff).replace(tzinfo=timezone.utc)
        if args.cutoff
        else datetime.now(timezone.utc)
    )
    prs = []
    for f in sorted(Path(args.raw).glob("*.jsonl")):
        prs.extend(read_jsonl(f))
    if not prs:
        print(f"No data in {args.raw}", file=sys.stderr)
        return 1
    rows = build_rows(prs, cutoff)
    expected = read_projects(args.expected) if args.expected else None
    summary = summarize(rows, cutoff.isoformat(), expected)
    index = write_site(summary, rows, args.out, args.posts)
    t = summary["totals"]
    print(f"{t['prs']} PRs, {t['agent']} agent, {t['human']} human, {t['automation']} automation")
    print(f"projects in comparison: {len(summary['included_repos'])} of {len(summary['per_repo'])}")
    for o in summary["outcomes"]:
        e = summary["all_agents"][o["key"]]
        print(
            f"  {o['label']:<38} {describe(e, o['kind']):>15}  {_fmt_ci(e, o['kind'])}"
            f"  (matched {e['matched_agent_prs']}/{e['agent_prs']})"
        )
    if warning := missing_note(summary):
        # The ::warning:: form shows up on the run's page in GitHub Actions.
        print(f"::warning::{warning}" if os.environ.get("GITHUB_ACTIONS") else f"WARNING: {warning}")
    print(f"report -> {index}")
    return 0


def _audit(args) -> int:
    prs = []
    for f in sorted(Path(args.raw).glob("*.jsonl")):
        prs.extend(read_jsonl(f))
    print(audit(prs, samples=args.samples))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="adi", description="Agent Delivery Index")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="fetch PRs for one GitHub project")
    c.add_argument("repo", help="owner/name")
    c.add_argument("--days", type=int, default=120)
    c.add_argument("--max-prs", type=int, default=10000)
    c.add_argument("--out")
    c.set_defaults(func=_collect)
    a = sub.add_parser("analyze", help="build the report from collected data")
    a.add_argument("--raw", default="data/raw")
    a.add_argument("--out", default="site")
    a.add_argument("--cutoff", help="ISO date; defaults to now")
    a.add_argument("--expected", help="file listing the projects that should have data, e.g. repos.txt")
    a.add_argument("--posts", help="folder of .html posts to publish with the report and link from it")
    a.set_defaults(func=_analyze)
    au = sub.add_parser("audit", help="print attribution samples for manual checking")
    au.add_argument("--raw", default="data/raw")
    au.add_argument("--samples", type=int, default=4)
    au.set_defaults(func=_audit)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
