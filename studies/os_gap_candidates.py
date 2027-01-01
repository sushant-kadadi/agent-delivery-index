"""Find projects for the OS gap study, ranked by how many agent PRs they have.

Follows the rule in HYPOTHESES-os-gap.md. It reads CI setup and PR authorship only. It never
asks GitHub whether any test passed or failed.

``scan``   lists popular, active projects whose PRs run tests on Linux and on Windows or macOS.
``count``  counts agent and human PRs in those projects, and prints the top of the ranking.

Needs PyYAML and a GitHub token. Run from the repository root.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

from adi.attribution import classify
from adi.collect import BODY_LIMIT, GitHubError, _post, _token
from adi.osgap import _GaveUp, _Incomplete, _patiently, _wait_for_reset
from adi.outcomes import parse_ts

MIN_STARS = 5000
ACTIVE_SINCE = "2026-12-01"
SINCE, UNTIL = "2026-09-03T00:00:00Z", "2027-01-01T00:00:00Z"  # 120 days
DAYS = 120

SYSTEMS = {
    "linux": re.compile(r"ubuntu|linux", re.I),
    "windows": re.compile(r"windows|\bwin(?:32|64|-|\b)", re.I),
    "macos": re.compile(r"macos|darwin|\bosx\b|\bmac\b", re.I),
}
TEST = re.compile(r"(?<!la)tests?\b|(?<!la)test[-_:]|nextest|pytest|vitest|\btox\b|\bnox\b", re.I)

SEARCH = """
query($q: String!, $size: Int!, $cursor: String) {
  rateLimit { remaining resetAt }
  search(query: $q, type: REPOSITORY, first: $size, after: $cursor) {
    repositoryCount
    pageInfo { hasNextPage endCursor }
    nodes { ... on Repository {
      nameWithOwner stargazerCount
      object(expression: "HEAD:.github/workflows") {
        ... on Tree { entries { name object { ... on Blob { text } } } }
      }
    } }
  }
}
"""
PRS = """
  pullRequests(first: %d, after: %s, orderBy: {field: CREATED_AT, direction: DESC}) {
    pageInfo { hasNextPage endCursor }
    nodes {
      createdAt body headRefName author { login __typename }
      commits(last: %d) { nodes { commit { message } } }
    }
  }
"""


def ask(query: str, variables: dict, what: str, tries: int = 8) -> dict:
    def once():
        data = _post({"query": query, "variables": variables}, _token())
        errors = [e for e in data.get("errors") or [] if e.get("type") != "NOT_FOUND"]
        if errors or not data.get("data"):
            raise _Incomplete("; ".join(e.get("message", "")[:200] for e in errors) or "empty reply")
        rate = data["data"].get("rateLimit") or {}
        if rate.get("remaining", 1000) < 20:
            _wait_for_reset(parse_ts(rate["resetAt"]), say)
        return data["data"]

    return _patiently(once, what, say, tries)


def say(text: str) -> None:
    print(text, flush=True)


# --- Which projects test on more than one system ------------------------------------------------


def _triggers(workflow: dict) -> dict:
    on = workflow.get("on", workflow.get(True))  # YAML reads a bare "on" as true
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return dict.fromkeys(on)
    return on or {}


def _jobs(workflow: dict) -> dict:
    jobs = workflow.get("jobs")
    return {k: j for k, j in jobs.items() if isinstance(j, dict)} if isinstance(jobs, dict) else {}


def _local_call(job: dict) -> str | None:
    uses = job.get("uses")
    return Path(uses).name if isinstance(uses, str) and uses.startswith("./.github/workflows/") else None


def paired_jobs(files: dict[str, str]) -> list[dict]:
    """Test jobs that pull requests start, with the systems each one names."""
    workflows = {}
    for name, text in files.items():
        try:
            w = yaml.safe_load(text or "")
        except (yaml.YAMLError, ValueError):
            continue
        if isinstance(w, dict):
            workflows[name] = w
    todo = [n for n, w in workflows.items() if "pull_request" in _triggers(w)]
    reached: dict[str, None] = {}
    while todo:
        name = todo.pop()
        if name in reached:
            continue
        reached[name] = None
        todo += [c for j in _jobs(workflows[name]).values() if (c := _local_call(j)) in workflows]
    found = []
    for name in reached:
        for job_id, job in _jobs(workflows[name]).items():
            runner = json.dumps(job.get("runs-on", ""), default=str)
            matrix = json.dumps((job.get("strategy") or {}), default=str) if "matrix" in str(job) else ""
            where = runner + (matrix if "matrix" in runner or job.get("uses") else "")
            where += json.dumps(job.get("with") or {}, default=str) if job.get("uses") else ""
            steps = [s for s in job.get("steps") or [] if isinstance(s, dict)]
            commands = [str(s.get("run") or "") for s in steps]
            text = " ".join([job_id, str(job.get("name") or ""), str(job.get("uses") or ""), *commands])
            if not TEST.search(text):
                continue
            lines = [ln.strip() for c in commands for ln in c.splitlines() if TEST.search(ln)]
            found.append(
                {
                    "workflow": name,
                    "job": job_id,
                    "name": str(job.get("name") or "")[:120],
                    "systems": [s for s, rx in SYSTEMS.items() if rx.search(where)],
                    "dynamic": "fromJson" in where or "inputs." in runner,
                    "if": str(job.get("if") or "")[:160],
                    "where": where[:700],
                    "uses": str(job.get("uses") or "")[:120],
                    "run": [ln[:140] for ln in lines[:4]],
                }
            )
    return found


def could_pair(jobs: list[dict]) -> bool:
    systems = {s for j in jobs for s in j["systems"]}
    return ("linux" in systems and len(systems) > 1) or any(j["dynamic"] for j in jobs)


def scan(out: Path) -> None:
    kept, seen = {}, 0
    ranges = [(MIN_STARS, 1_000_000)]
    while ranges:
        low, high = ranges.pop()
        q = f"stars:{low}..{high} pushed:>={ACTIVE_SINCE} fork:false archived:false"
        cursor, size, first = None, 20, True
        while True:
            try:
                page = ask(SEARCH, {"q": q, "size": size, "cursor": cursor}, "search", 1 if size > 1 else 8)[
                    "search"
                ]
            except _GaveUp:
                if size == 1:
                    raise
                size = max(1, size // 2)  # projects with many workflow files make a page too slow
                continue
            if first and page["repositoryCount"] > 1000 and high > low:
                middle = int((low * min(high, 400_000)) ** 0.5)  # most projects are near the low end
                middle = min(max(middle, low), high - 1)
                ranges += [(low, middle), (middle + 1, high)]
                break
            if first:
                say(f"stars {low}..{high}: {page['repositoryCount']} projects")
            first = False
            for repo in page["nodes"]:
                if not repo:
                    continue
                seen += 1
                entries = (repo.get("object") or {}).get("entries") or []
                files = {
                    e["name"]: (e.get("object") or {}).get("text") or ""
                    for e in entries
                    if e["name"].endswith((".yml", ".yaml"))
                }
                jobs = paired_jobs(files)
                if could_pair(jobs):
                    kept[repo["nameWithOwner"]] = {"stars": repo["stargazerCount"], "jobs": jobs}
            if not page["pageInfo"]["hasNextPage"]:
                break
            cursor, size = page["pageInfo"]["endCursor"], min(size * 2, 20)
    out.write_text(json.dumps({"searched": seen, "projects": kept}))
    say(f"searched {seen} projects, {len(kept)} may test PRs on more than one system")


# --- How many agent PRs they have ------------------------------------------------------------------


def _group(node: dict) -> str:
    author = node.get("author") or {}
    return classify(
        {
            "author": author.get("login") or "ghost",
            "author_type": author.get("__typename") or "User",
            "body": (node.get("body") or "")[:BODY_LIMIT],
            "head_ref": node.get("headRefName") or "",
            "commit_messages": [c["commit"]["message"] for c in node["commits"]["nodes"]],
        }
    ).group


def estimate(repos: list[str]) -> dict[str, float]:
    """A rough 120-day count of agent PRs, from each project's newest 50 PRs."""
    out, todo = {}, [repos[i : i + 5] for i in range(0, len(repos), 5)]
    since, until = parse_ts(SINCE), datetime.now(timezone.utc)
    while todo:
        batch = todo.pop()
        parts = []
        for i, repo in enumerate(batch):
            owner, name = repo.split("/")
            parts.append(f'r{i}: repository(owner: "{owner}", name: "{name}") {{ {PRS % (50, "null", 10)} }}')
        query = "{ rateLimit { remaining resetAt } " + " ".join(parts) + " }"
        try:
            data = ask(query, {}, "estimate", 1 if len(batch) > 1 else 3)
        except (_GaveUp, GitHubError) as exc:
            if len(batch) > 1:
                todo += [[r] for r in batch]
            else:
                say(f"  could not estimate {batch[0]}: {exc}")
            continue
        for i, repo in enumerate(batch):
            page = (data.get(f"r{i}") or {}).get("pullRequests") or {"nodes": []}
            recent = [n for n in page["nodes"] if parse_ts(n["createdAt"]) >= since]
            if not recent:
                continue
            agents = sum(_group(n) == "agent" for n in recent)
            whole = len(recent) < len(page["nodes"]) or len(page["nodes"]) < 50
            days = (
                DAYS
                if whole
                else (until - min(parse_ts(n["createdAt"]) for n in recent)).total_seconds() / 86400
            )
            out[repo] = agents * DAYS / max(days, 0.25)
    return out


def exact(repo: str) -> Counter:
    """Agent, human and automation PRs opened in the 120 days."""
    owner, name = repo.split("/")
    since, until, cursor, size, groups = parse_ts(SINCE), parse_ts(UNTIL), "null", 100, Counter()
    while True:
        body = PRS % (size, cursor, 30)
        query = f'{{ rateLimit {{ remaining resetAt }} repository(owner: "{owner}", name: "{name}") {{ {body} }} }}'
        try:
            page = ask(query, {}, repo, 1 if size > 10 else 8)["repository"]["pullRequests"]
        except _GaveUp:
            if size <= 10:
                raise
            size //= 2
            continue
        for n in page["nodes"]:
            created = parse_ts(n["createdAt"])
            if created < since:
                return groups
            if created < until:
                groups[_group(n)] += 1
        if not page["pageInfo"]["hasNextPage"]:
            return groups
        cursor = json.dumps(page["pageInfo"]["endCursor"])


def count(found: Path, out: Path, limit: int) -> None:
    projects = json.loads(found.read_text())["projects"]
    guess = estimate(sorted(projects))
    order = sorted(guess, key=lambda r: -guess[r])
    say(
        f"estimated {len(guess)} projects, {sum(g >= 50 for g in guess.values())} with about 50 or more agent PRs"
    )
    rows = []
    for repo in order[:limit]:
        if guess[repo] < 40:
            break
        try:
            g = exact(repo)
        except (GitHubError, KeyError, TypeError) as exc:
            say(f"  could not count {repo}: {exc}")
            continue
        rows.append(
            {"repo": repo, "stars": projects[repo]["stars"], "agent": g["agent"], "human": g["human"]}
        )
        say(f"  {repo}: about {guess[repo]:.0f}, counted {g['agent']} agent and {g['human']} human")
    rows.sort(key=lambda r: -r["agent"])
    out.write_text(json.dumps({"rows": rows, "estimates": guess}))
    for r in rows:
        say("ROW " + json.dumps(r))
    for r in rows:
        for j in projects[r["repo"]]["jobs"]:
            if len(j["systems"]) > 1 or j["dynamic"] or set(j["systems"]) & {"windows", "macos"}:
                say("JOB " + json.dumps({"repo": r["repo"], **j}))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("step", choices=["scan", "count"])
    p.add_argument("--dir", type=Path, default=Path("candidates"))
    p.add_argument("--limit", type=int, default=70, help="how many projects to count exactly")
    a = p.parse_args()
    a.dir.mkdir(parents=True, exist_ok=True)
    if a.step == "scan":
        scan(a.dir / "scan.json")
    else:
        count(a.dir / "scan.json", a.dir / "count.json", a.limit)
