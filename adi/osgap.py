"""Collect CI results for the OS gap study (see HYPOTHESES-os-gap.md).

For every pull request in a project, this finds each version that CI tested and how the
paired test jobs listed in ``os_pairs.json`` ended on Linux, Windows and macOS.

Nothing here compares agents with people. ``check`` reports how much data was found and
never what passed or failed, so the collector can be tested without seeing the answer.

How it stays within GitHub's limits: one REST request lists 100 workflow runs, and one
GraphQL request reads the jobs of many runs at once.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .attribution import classify
from .collect import (
    MAX_FAILURES,
    TEMPORARY_ERRORS,
    GitHubError,
    _backoff,
    _is_temporary,
    _post,
    _token,
    fetch_repo,
    normalize,
)
from .outcomes import parse_ts

REST = "https://api.github.com"
SYSTEMS = ("linux", "windows", "macos")
BASE_WINDOW = timedelta(
    hours=24
)  # a job that also failed on the base branch this recently is not the PR's fault
MIN_USABLE = 50  # agent PRs and human PRs a project needs, from HYPOTHESES-os-gap.md
LIST_LIMIT = 1000  # GitHub returns at most this many runs per search, so longer lists are split by date
SUITES_PER_REQUEST = 15
NOT_NEEDED = "CI ran without the paired jobs"

PR_FIELDS = """
        isDraft baseRefName
        headRepositoryOwner { login }
        timelineItems(first: 50, itemTypes: [READY_FOR_REVIEW_EVENT, CONVERT_TO_DRAFT_EVENT]) {
          nodes {
            __typename
            ... on ReadyForReviewEvent { createdAt }
            ... on ConvertToDraftEvent { createdAt }
          }
        }
"""
# checkType ALL also returns the earlier attempts of jobs that were re-run.
JOBS_QUERY = """
query($ids: [ID!]!) {
  rateLimit { remaining resetAt }
  nodes(ids: $ids) {
    ... on CheckSuite {
      id
      checkRuns(first: 100, filterBy: {checkType: ALL}) {
        pageInfo { hasNextPage endCursor }
        nodes { databaseId name status conclusion startedAt }
      }
    }
  }
}
"""
MORE_JOBS_QUERY = (
    JOBS_QUERY.replace("$ids: [ID!]!", "$id: ID!, $cursor: String")
    .replace("nodes(ids: $ids)", "node(id: $id)")
    .replace("first: 100,", "first: 100, after: $cursor,")
)


# --- Which jobs belong together -------------------------------------------------------------


def read_pairs(path: str | Path) -> dict[str, list[dict]]:
    """The job pairs for each project, with compiled patterns."""
    projects = json.loads(Path(path).read_text())
    for repo, suites in projects.items():
        for s in suites:
            if "linux" not in s or not ("windows" in s or "macos" in s):
                raise ValueError(f"{repo}: suite {s.get('suite')!r} needs linux and windows or macos")
            for system in SYSTEMS:
                if system in s:
                    s[system] = re.compile(s[system])
    return projects


def workflow_files(suites: list[dict]) -> list[str]:
    """The workflow files that hold a project's paired jobs. A suite can name one, or a list."""
    named = [s["workflow"] for s in suites]
    return sorted({f for w in named for f in ([w] if isinstance(w, str) else w)})


def match_job(name: str, suites: list[dict]) -> tuple[str, str] | None:
    """``(pair, system)`` for a paired test job, or None for any other job.

    A pattern can hold a ``key`` group, for example the name of a test project. Jobs are then
    paired only with jobs that have the same key.
    """
    for s in suites:
        for system in SYSTEMS:
            m = s[system].search(name) if system in s else None
            if m:
                key = m.groupdict().get("key")
                return (f"{s['suite']}: {key}" if key else s["suite"]), system
    return None


def _ending(check: dict) -> str:
    """``pass``, ``fail``, ``skip`` or ``cut`` (stopped, timed out or never finished)."""
    if check.get("status") != "COMPLETED":
        return "cut"
    return {"SUCCESS": "pass", "FAILURE": "fail", "SKIPPED": "skip", "NEUTRAL": "skip"}.get(
        check.get("conclusion"), "cut"
    )


def read_jobs(checks: list[dict], suites: list[dict]) -> list[dict]:
    """One entry per paired job, with its first result and its final result.

    A job that failed and then passed when re-run on the same commit has ``first`` fail and
    ``final`` pass: a flaky test.
    """
    attempts: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for c in checks:
        hit = match_job(c["name"], suites)
        if hit:
            attempts[(*hit, c["name"])].append(c)
    jobs = []
    for (pair, system, name), tries in sorted(attempts.items()):
        tries.sort(key=lambda c: (c.get("startedAt") or "", c.get("databaseId") or 0))
        endings = [_ending(c) for c in tries]
        finished = [e for e in endings if e in ("pass", "fail")]
        if finished:
            first, final = finished[0], "pass" if "pass" in finished else "fail"
        else:
            first = final = "cut" if "cut" in endings else "skip"
        jobs.append(
            {
                "pair": pair,
                "system": system,
                "name": name,
                "first": first,
                "final": final,
                "base_failed": None,
            }
        )
    return jobs


# --- How one version of a pull request did ----------------------------------------------------


def _side(jobs: list[dict], field: str) -> str | None:
    """Result of one system in one pair. None means the tests did not run there."""
    # A job that is also broken on the base branch says nothing about this PR.
    endings = {j[field] for j in jobs if not (j[field] == "fail" and j["base_failed"])} - {"skip"}
    for ending in ("fail", "cut", "pass"):
        if ending in endings:
            return ending
    return None


def version_result(jobs: list[dict], field: str = "final") -> dict:
    """Result per system over the pairs that finished on Linux and on another system.

    ``linux``, ``windows`` and ``macos`` are pass, fail or None. ``cut_short`` is true when a
    system failed while its counterpart was stopped, which hides which systems were affected.
    Use ``field="first"`` to count flaky failures too.
    """
    pairs: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for j in jobs:
        pairs[j["pair"]][j["system"]].append(j)
    seen: dict[str, set[str]] = {s: set() for s in SYSTEMS}
    cut_short = False
    for systems in pairs.values():
        sides = {s: _side(systems[s], field) if s in systems else None for s in SYSTEMS}
        others = [s for s in SYSTEMS[1:] if sides[s] in ("pass", "fail")]
        if sides["linux"] in ("pass", "fail") and others:
            for s in ("linux", *others):
                seen[s].add(sides[s])
        elif "fail" in sides.values() and "cut" in sides.values():
            cut_short = True
    out = {s: ("fail" if "fail" in seen[s] else "pass") if seen[s] else None for s in SYSTEMS}
    return {**out, "cut_short": cut_short and out["linux"] is None}


def is_usable(result: dict) -> bool:
    return result["linux"] is not None


def os_only_break(result: dict) -> int | None:
    """Main outcome. None unless the PR passed on Linux and finished on another system."""
    if result["linux"] != "pass":
        return None
    return int("fail" in (result["windows"], result["macos"]))


def linux_only_break(result: dict) -> int | None:
    """The mirror check: passed everywhere else, failed on Linux."""
    if result["linux"] is None or "fail" in (result["windows"], result["macos"]):
        return None
    return int(result["linux"] == "fail")


def ready_at(pr: dict) -> datetime | None:
    """When the PR was first open and not a draft. None if it never was."""
    events = sorted(pr["draft_events"], key=lambda e: e["at"])
    if events:
        if events[0]["event"] == "ready":  # it started as a draft
            return parse_ts(events[0]["at"])
    elif pr["is_draft"]:
        return None
    return parse_ts(pr["created_at"])


def ready_versions(pr: dict) -> list[dict]:
    """The versions that count, oldest first: the one marked ready for review, then every later one."""
    ready = ready_at(pr)
    if ready is None:
        return []
    versions = sorted(pr["versions"], key=lambda v: v["at"])
    before = [v for v in versions if parse_ts(v["at"]) < ready]
    return before[-1:] + [v for v in versions if parse_ts(v["at"]) >= ready]


def first_ready_version(pr: dict) -> dict | None:
    """The first version with finished paired tests from the time the PR was ready for review."""
    return next((v for v in ready_versions(pr) if is_usable(version_result(v["jobs"]))), None)


def why_left_out(pr: dict) -> str:
    """Why a PR has no usable version, without saying what passed or failed."""
    if not pr["versions"]:
        return "CI never ran"
    versions = ready_versions(pr)
    if not versions:
        return "still a draft"
    if any(version_result(v["jobs"])["cut_short"] for v in versions):
        return "cut short"
    jobs = [j for v in versions for j in v["jobs"]]
    if not jobs:
        seen = any(v.get("other_jobs") for v in versions)
        return NOT_NEEDED if seen else "no CI jobs at all (waiting for approval or cancelled)"
    if all(j["final"] == "skip" for j in jobs):
        return "paired jobs skipped"
    ran = {j["system"] for j in jobs if j["final"] != "skip"}
    return "stopped or unfinished" if "linux" in ran and len(ran) > 1 else "ran on one side only"


# --- Talking to GitHub ------------------------------------------------------------------------


def _get(url: str, token: str) -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "agent-delivery-index",
    }
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as resp:
        return json.loads(resp.read())


class _Incomplete(RuntimeError):
    """GraphQL answered with an error or with missing data."""


class _GaveUp(GitHubError):
    """A request kept failing."""


def _wait_for_reset(reset: datetime, log) -> None:
    wait = max(0.0, (reset - datetime.now(timezone.utc)).total_seconds()) + 5
    log(f"  rate limit reached, waiting {int(wait)}s")
    time.sleep(wait)


def _patiently(ask, what: str, log, max_failures: int = MAX_FAILURES):
    """Call ``ask`` until it works. Waits out rate limits, and gives up after repeated errors."""
    failures = 0
    while True:
        try:
            return ask()
        except TEMPORARY_ERRORS as exc:
            headers = getattr(exc, "headers", None) or {}
            if headers.get("X-RateLimit-Remaining") == "0" and headers.get("X-RateLimit-Reset"):
                _wait_for_reset(datetime.fromtimestamp(int(headers["X-RateLimit-Reset"]), timezone.utc), log)
                continue
            if not _is_temporary(exc):
                raise GitHubError(f"{what}: GitHub refused the request ({exc})") from exc
            problem: Exception = exc
        except _Incomplete as exc:
            problem = exc
        failures += 1
        if failures > max_failures:
            raise _GaveUp(f"{what}: giving up after repeated errors ({problem})") from problem
        log(f"  retrying {what} after: {problem}")
        time.sleep(_backoff(failures, problem))


def _stamp(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def list_runs(
    repo: str, workflow: str, event: str, start: datetime, end: datetime, token: str, get=_get, log=print
) -> list[dict]:
    """Every run of one workflow for one event, between two times."""
    base = f"{REST}/repos/{repo}/actions/workflows/{urllib.parse.quote(workflow)}/runs"

    def page(a: datetime, b: datetime, n: int) -> dict:
        query = {"event": event, "created": f"{_stamp(a)}..{_stamp(b)}", "per_page": 100, "page": n}
        url = f"{base}?{urllib.parse.urlencode(query)}"
        return _patiently(lambda: get(url, token), f"{repo} {workflow} runs", log)

    found: dict[int, dict] = {}
    todo = [(start, end)]
    while todo:
        a, b = todo.pop()
        first = page(a, b, 1)
        total = first["total_count"]
        if total >= LIST_LIMIT and b - a > timedelta(minutes=2):
            middle = a + (b - a) / 2
            todo += [(a, middle), (middle, b)]
            continue
        runs = first["workflow_runs"]
        for n in range(2, min(total, LIST_LIMIT) // 100 + 2):
            if len(runs) >= total:
                break
            runs = runs + page(a, b, n)["workflow_runs"]
        for r in runs:
            owner = ((r.get("head_repository") or {}).get("owner") or {}).get("login")
            found[r["id"]] = {
                "sha": r["head_sha"],
                "branch": r.get("head_branch") or "",
                "owner": (owner or "").lower(),  # empty when a fork has been deleted
                "at": r["created_at"],
                "suite_id": r["check_suite_node_id"],
            }
    return list(found.values())


def fetch_checks(suite_ids: list[str], token: str, post=_post, log=print) -> dict[str, list[dict]]:
    """The jobs of many workflow runs, by check suite ID."""

    def ask(query: str, variables: dict, field: str):
        data = post({"query": query, "variables": variables}, token)
        errors = data.get("errors") or []
        text = "; ".join(e.get("message", "") for e in errors)
        if any((e.get("extensions") or {}).get("code") for e in errors):
            raise GitHubError(f"jobs: GitHub could not read the query ({text})")
        found = (data.get("data") or {}).get(field)
        # A run that GitHub has deleted comes back as an empty entry next to a NOT_FOUND error.
        if not found or any(e.get("type") != "NOT_FOUND" for e in errors):
            raise _Incomplete(text or "empty reply")
        rate = data["data"].get("rateLimit") or {}
        if rate.get("remaining", 1000) < 20:
            _wait_for_reset(parse_ts(rate["resetAt"]), log)
        return found

    out: dict[str, list[dict]] = {}
    ids = list(dict.fromkeys(suite_ids))
    todo = [ids[i : i + SUITES_PER_REQUEST] for i in range(0, len(ids), SUITES_PER_REQUEST)]
    while todo:
        batch = todo.pop()
        big = len(batch) > 1
        try:
            nodes = _patiently(
                lambda b=batch: ask(JOBS_QUERY, {"ids": b}, "nodes"), "jobs", log, 2 if big else MAX_FAILURES
            )
        except _GaveUp:
            if not big:
                raise
            half = len(batch) // 2  # a large reply can time out, so ask for fewer runs at once
            todo += [batch[:half], batch[half:]]
            continue
        for node in nodes:
            if not node:
                continue
            jobs, page = list(node["checkRuns"]["nodes"]), node["checkRuns"]["pageInfo"]
            while page["hasNextPage"]:
                more = {"id": node["id"], "cursor": page["endCursor"]}
                rest = _patiently(lambda v=more: ask(MORE_JOBS_QUERY, v, "node"), "more jobs", log)
                jobs += rest["checkRuns"]["nodes"]
                page = rest["checkRuns"]["pageInfo"]
            out[node["id"]] = jobs
    return out


# --- Putting it together ------------------------------------------------------------------------


def parse_pr(node: dict, repo: str) -> dict:
    kinds = {"ReadyForReviewEvent": "ready", "ConvertToDraftEvent": "draft"}
    events = (node.get("timelineItems") or {}).get("nodes") or []
    return {
        **normalize(node, repo),
        "is_draft": bool(node.get("isDraft")),
        "draft_events": [{"event": kinds[e["__typename"]], "at": e["createdAt"]} for e in events],
        "base_ref": node.get("baseRefName") or "",
        "head_owner": ((node.get("headRepositoryOwner") or {}).get("login") or "").lower(),
    }


def assign_runs(prs: list[dict], runs: list[dict]) -> dict[int, list[dict]]:
    """Runs by PR number.

    A run belongs to the PR with the same fork and branch that was open at the time. Different
    forks often use the same branch name, and one branch can have several PRs over time.
    Runs from deleted forks are matched by commit instead.
    """
    by_branch: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_commit: dict[str, list[dict]] = defaultdict(list)
    for p in prs:
        by_branch[(p["head_owner"], p["head_ref"])].append(p)
        for sha in p["commit_shas"]:
            by_commit[sha].append(p)
    slack = timedelta(minutes=5)
    out: dict[int, list[dict]] = defaultdict(list)
    for r in runs:
        at = parse_ts(r["at"])
        options = by_branch[(r["owner"], r["branch"])] if r["owner"] else by_commit[r["sha"]]
        was_open = [
            p
            for p in options
            if parse_ts(p["created_at"]) - slack <= at
            and (not p["closed_at"] or at <= parse_ts(p["closed_at"]) + slack)
        ]
        if was_open:
            out[max(was_open, key=lambda p: p["created_at"])["number"]].append(r)
    return out


def _mark_base_failures(prs: list[dict], base_runs: list[dict], suites, token, post, log) -> None:
    """For each failed job, note whether it also failed on the base branch in the 24 hours before."""
    by_branch: dict[str, list[dict]] = defaultdict(list)
    for r in base_runs:
        by_branch[r["branch"]].append(r)
    needed: dict[str, None] = {}
    failing = []
    for p in prs:
        for v in p["versions"]:
            failed = [j for j in v["jobs"] if "fail" in (j["first"], j["final"])]
            if failed:
                at = parse_ts(v["at"])
                recent = [r for r in by_branch[p["base_ref"]] if at - BASE_WINDOW <= parse_ts(r["at"]) <= at]
                failing.append((failed, recent))
                needed.update(dict.fromkeys(r["suite_id"] for r in recent))
    checks = fetch_checks(list(needed), token, post, log)
    results = {
        suite: {j["name"]: j["final"] for j in read_jobs(jobs, suites)} for suite, jobs in checks.items()
    }
    for failed, recent in failing:
        for j in failed:
            seen = [results.get(r["suite_id"], {}).get(j["name"]) for r in recent]
            finished = [s for s in seen if s in ("pass", "fail")]
            j["base_failed"] = "fail" in finished if finished else None


def collect_repo(
    repo: str,
    suites: list[dict],
    days: int = 120,
    max_prs: int = 10000,
    token=None,
    get=_get,
    post=_post,
    log=print,
    skip_days: int = 0,
) -> list[dict]:
    """Every PR in the window, with all versions that CI tested and how the paired jobs ended.

    ``skip_days`` leaves out the newest PRs, whose CI may still be waiting for approval.
    """
    token = token or _token()
    fetch_all = 10**6 if skip_days else max_prs  # the cap applies after the newest are dropped
    prs = fetch_repo(repo, days, fetch_all, token, post, log, extra=PR_FIELDS, parse=parse_pr)
    newest = datetime.now(timezone.utc) - timedelta(days=skip_days)
    prs = [p for p in prs if parse_ts(p["created_at"]) <= newest][:max_prs]
    for p in prs:
        p["versions"] = []
    if not prs:
        return prs
    start = min(parse_ts(p["created_at"]) for p in prs) - timedelta(minutes=5)
    end = datetime.now(timezone.utc)
    workflows = workflow_files(suites)
    runs = [r for w in workflows for r in list_runs(repo, w, "pull_request", start, end, token, get, log)]
    log(f"  {repo}: {len(prs)} PRs, {len(runs)} CI runs")
    mine = assign_runs(prs, runs)
    checks = fetch_checks([r["suite_id"] for rs in mine.values() for r in rs], token, post, log)
    for p in prs:
        by_sha: dict[str, list[dict]] = defaultdict(list)
        for r in mine.get(p["number"], []):
            by_sha[r["sha"]].append(r)
        for sha, rs in by_sha.items():
            found = [c for r in rs for c in checks.get(r["suite_id"], [])]
            jobs = read_jobs(found, suites)
            # Kept only to explain why a PR was left out, and to spot job names that need updating.
            others = [] if jobs else sorted({c["name"] for c in found})[:50]
            p["versions"].append(
                {"sha": sha, "at": min(r["at"] for r in rs), "jobs": jobs, "other_jobs": others}
            )
        p["versions"].sort(key=lambda v: v["at"])
    before = start - BASE_WINDOW
    base_runs = [r for w in workflows for r in list_runs(repo, w, "push", before, end, token, get, log)]
    _mark_base_failures(prs, base_runs, suites, token, post, log)
    return prs


def check(prs: list[dict]) -> str:
    """How much usable data was found, per project. Never says what passed or failed."""
    by_repo: dict[str, list[dict]] = defaultdict(list)
    for p in prs:
        by_repo[p["repo"]].append(p)
    lines = []
    for repo, items in sorted(by_repo.items()):
        usable, reasons, groups, systems, names = 0, Counter(), Counter(), Counter(), defaultdict(set)
        instead: Counter = Counter()
        for p in items:
            for v in p["versions"]:
                for j in v["jobs"]:
                    names[j["system"]].add(j["name"])
            v = first_ready_version(p)
            if v:
                usable += 1
                groups[classify(p).group] += 1
                systems.update(s for s, r in version_result(v["jobs"]).items() if s in SYSTEMS and r)
            else:
                reasons[why_left_out(p)] += 1
                if why_left_out(p) == NOT_NEEDED:
                    instead.update({n for v in ready_versions(p) for n in v["other_jobs"]})
        enough = min(groups["agent"], groups["human"]) >= MIN_USABLE
        lines += [
            f"\n{repo}: {len(items)} PRs, {usable} usable",
            "  left out: " + (", ".join(f"{n} {why}" for why, n in reasons.most_common()) or "none"),
            f"  usable by group: {groups['agent']} agent, {groups['human']} human"
            f" ({'enough' if enough else f'needs {MIN_USABLE} of each'})",
        ]
        for s in SYSTEMS:
            if names[s]:
                some = ", ".join(sorted(names[s])[:3])
                lines.append(f"  {s}: {systems[s]} PRs, {len(names[s])} job names, e.g. {some}")
        if instead:
            common = "; ".join(f"{name} ({n})" for name, n in instead.most_common(12))
            lines.append(f"  jobs seen without the paired ones: {common}")
        if not usable:
            lines.append("  WARNING: no usable PRs. Check the job names in os_pairs.json.")
    return "\n".join(lines).strip()


def pooled_rate(prs: list[dict]) -> str:
    """OS-only breaks across all projects, with agents and people added together.

    The plan uses this once after collection, to check the 6% behind the sample size.
    """
    by_repo: dict[str, list[int]] = defaultdict(list)
    for p in prs:
        v = first_ready_version(p) if classify(p).group != "automation" else None
        broke = os_only_break(version_result(v["jobs"])) if v else None
        if broke is not None:
            by_repo[p["repo"]].append(broke)
    if not by_repo:
        return "No usable PRs."
    rate = sum(sum(v) / len(v) for v in by_repo.values()) / len(by_repo)
    count = sum(len(v) for v in by_repo.values())
    return f"OS-only breaks, everyone together: {rate:.1%} ({count} PRs, {len(by_repo)} projects counted equally)"
