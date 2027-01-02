"""Find projects for the OS gap study, ranked by how many agent PRs they have.

Follows the rules in HYPOTHESES-os-gap.md. It reads CI setup and PR authorship only. It never
asks GitHub whether any test passed or failed.

``scan``   lists popular, active projects whose PRs run tests on Linux and on Windows or macOS.
``rank``   keeps projects whose jobs seem to run the same tests on both, then ranks them by agent PRs.
``count``  counts every PR in the named projects. The final order uses these counts.

``rank`` only makes a shortlist. Reading every PR in thousands of projects would take days at
GitHub's request limit, so it reads up to 40 PRs on each of six days. Checked against full counts,
its agent PR numbers were off by up to about two times, and ``too_fast`` by much more. Read the
workflow files by hand, then run ``count``, before choosing a project or leaving one out.

Needs PyYAML and a GitHub token. Run from the repository root.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

import yaml

from adi.attribution import classify
from adi.collect import BODY_LIMIT, GitHubError, _post, _token
from adi.osgap import _GaveUp, _Incomplete, _patiently, _wait_for_reset
from adi.outcomes import parse_ts

MIN_STARS = 5000
ACTIVE_SINCE = "2026-12-01"
WINDOW = "2026-09-03..2026-12-31"  # 120 days
SAMPLE_DAYS = ["2026-09-16", "2026-10-07", "2026-10-28", "2026-11-11", "2026-12-02", "2026-12-16"]
SAMPLE_SIZE = 40  # PRs read per project and day
MIN_PRS = 400  # fewer than this in 120 days can't give enough agent and human PRs
FAST = 10  # PRs in one day from one account, above which it is probably not a person typing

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
SAMPLE = """
  search(query: "repo:%s is:pr created:%s", type: ISSUE, first: %d) {
    issueCount
    nodes { ... on PullRequest {
      body headRefName author { login __typename }
      commits(last: 10) { nodes { commit { message } } }
    } }
  }
"""
# A command that runs tests, as opposed to a job that only has "test" in its name.
RUNS_TESTS = re.compile(
    r"""cargo\s+(?:\S+\s+)*?(?:test|nextest|xtask)|pytest|go\ test|gotestsum|vitest|\bjest\b|playwright\ test
    |(?:npm|pnpm|yarn|bun|deno|npx|turbo|nx)\b.*\btests?\b|dotnet\s+test|ctest|\btox\b|\bnox\b
    |(?:mvn|mvnw|gradle|gradlew)\b.*(?:test|verify|check|build)|(?:make|ninja|just|task|mage|rake)\b.*(?:test|check)
    |bazel\w*\s+.*test|swift\s+test|flutter\s+test|zig\s+build.*test|meson\s+test|rspec|phpunit|unittest|runtests?
    |(?:uv|hatch|poetry|pdm)\s+run\b.*test""",
    re.I | re.X,
)
NOT_ORDINARY = re.compile(
    r"label|workflow_dispatch|schedule|event_name\s*==\s*'push'|refs/heads|refs/tags", re.I
)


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
    return (
        Path(uses).name
        if isinstance(uses, str) and uses.startswith(("./.github/workflows/", "$/.github/workflows/"))
        else None
    )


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


def _for_ordinary_prs(job: dict) -> bool:
    """False if the job clearly needs a label, a push or a manual start. Errs towards keeping it."""
    condition = re.sub(r"!\s*contains\([^)]*\)", "", job["if"])  # "unless labeled" is fine
    return "||" in condition or len(job["if"]) >= 160 or not NOT_ORDINARY.search(condition)


def strict_pairs(jobs: list[dict]) -> list[dict]:
    """The jobs that seem to run tests on Linux and on Windows or macOS, or nothing.

    This is a first pass. The top of the ranking is then checked by hand.
    """
    real = [
        j for j in jobs if _for_ordinary_prs(j) and (j["uses"] or any(RUNS_TESTS.search(c) for c in j["run"]))
    ]
    elsewhere = {"windows", "macos"}
    for j in real:
        systems = set(j["systems"])
        # One job that runs on several systems, or one that calls another workflow for its tests.
        if systems & elsewhere and ("linux" in systems or j["uses"]):
            return real
    for workflow in {j["workflow"] for j in real}:  # or a job for each system
        systems = {s for j in real if j["workflow"] == workflow for s in j["systems"]}
        if "linux" in systems and systems & elsewhere:
            return real
    return []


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


def totals(repos: list[str]) -> dict[str, int]:
    """PRs opened in the 120 days."""
    out = {}
    for start in range(0, len(repos), 20):
        batch = repos[start : start + 20]
        parts = [
            f'r{i}: search(query: "repo:{r} is:pr created:{WINDOW}", type: ISSUE) {{ issueCount }}'
            for i, r in enumerate(batch)
        ]
        data = ask("{ rateLimit { remaining resetAt } " + " ".join(parts) + " }", {}, "totals")
        out.update({r: data[f"r{i}"]["issueCount"] for i, r in enumerate(batch)})
    return out


def sample(repo: str) -> dict:
    """Share of agent and human PRs on the sample days, and how many "human" PRs came too fast."""
    size = SAMPLE_SIZE
    while True:
        parts = [f"d{i}: {SAMPLE % (repo, day, size)}" for i, day in enumerate(SAMPLE_DAYS)]
        try:
            data = ask(
                "{ rateLimit { remaining resetAt } " + " ".join(parts) + " }", {}, repo, 1 if size > 5 else 8
            )
            break
        except _GaveUp:
            if size <= 5:
                raise
            size //= 2
    agent = human = fast = every = read = 0.0
    for i in range(len(SAMPLE_DAYS)):
        day = data[f"d{i}"]
        nodes = [n for n in day["nodes"] if n]
        if not nodes:
            continue
        scale = day["issueCount"] / len(nodes)  # each PR read stands for this many opened that day
        groups = [_group(n) for n in nodes]
        people = Counter(
            (n.get("author") or {}).get("login") for n, g in zip(nodes, groups, strict=True) if g == "human"
        )
        read += len(nodes)
        every += day["issueCount"]
        agent += groups.count("agent") * scale
        human += groups.count("human") * scale
        fast += sum(n * scale for n in people.values() if n * scale >= FAST)
    return {
        "read": int(read),
        "agent_share": agent / every if every else 0.0,
        "human_share": human / every if every else 0.0,
        "too_fast": fast / human if human else 0.0,
    }


def rank(found: Path, out: Path, show: int) -> None:
    projects = json.loads(found.read_text())["projects"]
    jobs = {r: pairs for r, p in projects.items() if (pairs := strict_pairs(p["jobs"]))}
    say(
        f"{len(jobs)} of {len(projects)} projects run tests on Linux and on Windows or macOS for ordinary PRs"
    )
    opened = totals(sorted(jobs))
    busy = sorted((r for r, n in opened.items() if n >= MIN_PRS), key=lambda r: -opened[r])
    say(f"{len(busy)} of them had at least {MIN_PRS} PRs in the 120 days")
    rows = []
    for repo in busy:
        try:
            s = sample(repo)
        except GitHubError as exc:
            say(f"  could not sample {repo}: {exc}")
            continue
        row = {"repo": repo, "stars": projects[repo]["stars"], "prs": opened[repo]}
        row |= {
            "agent": round(opened[repo] * s["agent_share"]),
            "human": round(opened[repo] * s["human_share"]),
        }
        row |= {"too_fast": round(s["too_fast"], 2), "read": s["read"]}
        rows.append(row)
        say("SAMPLED " + json.dumps(row))
        out.write_text(json.dumps(rows))  # so a run that is cut off still leaves something
    rows.sort(key=lambda r: -r["agent"])
    for r in rows[:show]:
        for j in jobs[r["repo"]]:
            say("JOB " + json.dumps({"repo": r["repo"], **{k: v for k, v in j.items() if v}}))


PAGE = """
query($owner: String!, $name: String!, $size: Int!, $cursor: String) {
  rateLimit { remaining resetAt }
  repository(owner: $owner, name: $name) {
    pullRequests(first: $size, after: $cursor, orderBy: {field: CREATED_AT, direction: DESC}) {
      pageInfo { endCursor }
      nodes {
        createdAt body headRefName author { login __typename }
        commits(last: 30) { nodes { commit { message } } }
      }
    }
  }
}
"""


def count(repo: str) -> dict:
    """Agent, human and automation PRs opened in the 120 days, and how many "human" ones came too fast."""
    first, last = WINDOW.split("..")
    owner, name = repo.split("/")
    size, cursor, groups, people = 100, None, Counter(), Counter()

    def result() -> dict:
        fast = sum(n for n in people.values() if n >= FAST)
        return {**groups, "too_fast": round(fast / groups["human"], 3) if groups["human"] else 0.0}

    while True:
        where = {"owner": owner, "name": name, "size": size, "cursor": cursor}
        try:
            page = ask(PAGE, where, repo, 1 if size > 10 else 8)["repository"]["pullRequests"]
        except _GaveUp:
            if size <= 10:
                raise
            size //= 2
            continue
        for n in page["nodes"]:
            day = n["createdAt"][:10]
            if day < first:
                return result()
            if day <= last:
                group = _group(n)
                groups[group] += 1
                if group == "human":
                    people[(n.get("author") or {}).get("login"), day] += 1
        if not page["nodes"]:
            return result()
        cursor = page["pageInfo"]["endCursor"]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("step", choices=["scan", "rank", "count"])
    p.add_argument("--dir", type=Path, default=Path("candidates"))
    p.add_argument("--show", type=int, default=80, help="how many projects to print the CI jobs of")
    p.add_argument("repos", nargs="*", help="for count: owner/name")
    a = p.parse_args()
    a.dir.mkdir(parents=True, exist_ok=True)
    if a.step == "scan":
        scan(a.dir / "scan.json")
    elif a.step == "rank":
        rank(a.dir / "scan.json", a.dir / "rank.json", a.show)
    else:
        for name in a.repos:
            say("COUNTED " + json.dumps({"repo": name, **count(name)}))
