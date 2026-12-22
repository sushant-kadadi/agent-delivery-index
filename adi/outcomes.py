"""Turn raw pull requests into one analysis row per PR.

Outcomes follow DORA's stability metrics, measured per change:

- ``merged_30d``: merged within 30 days of being opened.
- ``rework_14d``: after merge, a later fix PR changed at least one of the same
  source files within 14 days (DORA's deployment rework rate, per change).
- ``rework_linked_14d``: after merge, a later fix PR that explicitly refers to
  this PR (``#123`` or its URL) was merged within 14 days. Much rarer and more
  precise than ``rework_14d``.
- ``reverted_30d``: reverted within 30 days of merge.
- ``review_rounds``: reviews submitted by people other than the author.
- ``log_hours_to_merge``: log(1 + hours from open to merge).

Every outcome has an observation window. A PR only counts toward an outcome once
its full window has passed before the data cutoff (right-censoring). Otherwise
recent PRs would look better simply because there has not been time for a fix.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from .attribution import classify

REWORK_DAYS = 14
REVERT_DAYS = 30
MERGE_DAYS = 30

FIX_TITLE = re.compile(r"\b(fix(es|ed)?|bug|regression|hotfix|hot-fix|revert|broken|crash)\b", re.I)
FIX_LABEL = re.compile(r"(bug|regression|hotfix|kind/bug|type: ?bug|fix)", re.I)
REVERT_TITLE = re.compile(r'^\s*revert\s+"(.+)"\s*$', re.I | re.S)
REVERTS_PR = re.compile(r"\breverts?\s+([\w.-]+/[\w.-]+)?#(\d+)\b", re.I)
PR_REF = re.compile(r"(?<![\w/])#(\d+)\b")
PR_URL = re.compile(r"github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)", re.I)
REVERTS_SHA = re.compile(r"this reverts commit ([0-9a-f]{7,40})", re.I)

# Files that change all the time for unrelated reasons. They don't count as
# evidence that a later fix touched the same code.
NOISE = re.compile(
    r"(^|/)(changelog[^/]*|changes[^/]*|news[^/]*|release[-_ ]?notes[^/]*|"
    r"package-lock\.json|yarn\.lock|pnpm-lock\.yaml|cargo\.lock|go\.sum|go\.mod|"
    r"poetry\.lock|uv\.lock|gemfile\.lock|composer\.lock|version(\.txt|\.py)?)$"
    r"|(^|/)(docs?|\.changeset|\.github)/"
    r"|\.(md|rst|txt|snap|lock)$",
    re.I,
)
TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|spec|testdata|fixtures?)/|(_test|\.test|\.spec|_spec)\.\w+$", re.I
)

CHANGE_TYPES = [
    ("docs", re.compile(r"^(docs?|documentation)\b|\b(readme|typo|docs?)\b", re.I)),
    ("test", re.compile(r"^tests?\b|\b(add|fix|update)s? (unit |e2e )?tests?\b", re.I)),
    ("fix", re.compile(r"^fix\b|\b(fix(es|ed)?|bug|regression|crash|broken)\b", re.I)),
    ("feature", re.compile(r"^(feat|feature|add)\b|\b(add|implement|support|introduce)\b", re.I)),
    (
        "refactor",
        re.compile(
            r"^(refactor|chore|cleanup|perf|style|build|ci)\b|\b(refactor|clean ?up|rename|remove)\b", re.I
        ),
    ),
]


def parse_ts(ts: str | None) -> datetime | None:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None


def change_type(title: str) -> str:
    t = re.sub(r"^\[[^\]]*\]\s*|^[\w./-]+:\s*(?=\w)", "", title.strip()) or title
    for name, rx in CHANGE_TYPES:
        if rx.search(title) or rx.search(t):
            return name
    return "other"


def size_bucket(lines: int) -> str:
    for limit, name in ((10, "xs"), (50, "s"), (200, "m"), (1000, "l")):
        if lines <= limit:
            return name
    return "xl"


def area(files: list[str]) -> str:
    tops = Counter(f.split("/", 1)[0] if "/" in f else "(root)" for f in files)
    return tops.most_common(1)[0][0] if tops else "(none)"


def source_files(files: list[str]) -> set[str]:
    return {f for f in files if not NOISE.search(f) and not TEST_PATH.search(f)}


def is_fix(pr: dict) -> bool:
    return bool(FIX_TITLE.search(pr["title"]) or any(FIX_LABEL.search(lb) for lb in pr.get("labels", [])))


def _local_numbers(pairs: list[tuple[str, str]], repo: str) -> set[int]:
    """PR numbers from (repo, number) references that point at ``repo``. No repo means this one."""
    return {int(n) for named, n in pairs if not named or named.lower() == repo.lower()}


def build_rows(prs: list[dict], cutoff: datetime) -> list[dict]:
    """One row per PR with attribution, strata and outcomes."""
    by_repo: dict[str, list[dict]] = defaultdict(list)
    for pr in prs:
        by_repo[pr["repo"]].append(pr)
    rows: list[dict] = []
    for repo, items in by_repo.items():
        rows.extend(_repo_rows(repo, items, cutoff))
    return rows


def _repo_rows(repo: str, prs: list[dict], cutoff: datetime) -> list[dict]:
    attrs = {pr["number"]: classify(pr) for pr in prs}
    merged = [p for p in prs if p.get("merged_at")]
    merged.sort(key=lambda p: p["merged_at"])

    # Index later fix PRs by the source files they touch.
    fixes_by_file: dict[str, list[tuple[datetime, int]]] = defaultdict(list)
    for p in merged:
        if attrs[p["number"]].group != "automation" and is_fix(p):
            when = parse_ts(p["merged_at"])
            for f in source_files(p["files"]):
                fixes_by_file[f].append((when, p["number"]))

    # Which PRs were reverted, and when.
    by_title: dict[str, list[dict]] = defaultdict(list)  # oldest first; titles can repeat
    for p in merged:
        by_title[p["title"].strip().lower()].append(p)
    by_sha: dict[str, dict] = {}
    for p in merged:
        for sha in [p.get("merge_commit"), *p.get("commit_shas", [])]:
            if sha:
                by_sha[sha] = p
    by_number = {p["number"]: p for p in prs}

    # Later fix PRs that explicitly refer to an earlier PR by number or URL.
    linked_fix_at: dict[int, list[datetime]] = defaultdict(list)
    for f in merged:
        if attrs[f["number"]].group == "automation" or not is_fix(f):
            continue
        text = f["title"] + "\n" + f["body"] + "\n" + "\n".join(f.get("commit_messages", []))
        refs = {int(n) for n in PR_REF.findall(text)} | _local_numbers(PR_URL.findall(text), repo)
        when = parse_ts(f["merged_at"])
        for n in refs:
            if n != f["number"] and n in by_number:
                linked_fix_at[n].append(when)
    reverted_at: dict[int, datetime] = {}
    for r in merged:
        when = parse_ts(r["merged_at"])
        targets: list[dict] = []
        m = REVERT_TITLE.match(r["title"])
        if m:
            # A change can be merged, reverted and merged again under one title. The revert
            # undoes the latest one merged before it, not the later second try.
            same = by_title.get(m.group(1).strip().lower(), [])
            targets.extend([p for p in same if parse_ts(p["merged_at"]) < when][-1:])
        text = r["body"] + "\n" + "\n".join(r.get("commit_messages", []))
        for num in _local_numbers(REVERTS_PR.findall(text), repo):
            if num in by_number:
                targets.append(by_number[num])
        for sha in REVERTS_SHA.findall(text):
            hit = by_sha.get(sha) or next((p for s, p in by_sha.items() if s.startswith(sha)), None)
            if hit:
                targets.append(hit)
        for t in targets:
            if t["number"] != r["number"] and t.get("merged_at") and parse_ts(t["merged_at"]) < when:
                prev = reverted_at.get(t["number"])
                reverted_at[t["number"]] = min(prev, when) if prev else when

    rows = []
    for p in prs:
        a = attrs[p["number"]]
        created = parse_ts(p["created_at"])
        merged_at = parse_ts(p.get("merged_at"))
        lines = (p.get("additions") or 0) + (p.get("deletions") or 0)
        row = {
            "repo": repo,
            "number": p["number"],
            "url": p["url"],
            "group": a.group,
            "agent": a.agent,
            "tier": a.tier,
            "mode": a.mode,
            "created_at": p["created_at"],
            "merged_at": p.get("merged_at"),
            "lines": lines,
            "size": size_bucket(lines),
            "type": change_type(p["title"]),
            "area": area(p["files"]),
            "merged_30d": None,
            "rework_14d": None,
            "rework_linked_14d": None,
            "reverted_30d": None,
            "review_rounds": None,
            "log_hours_to_merge": None,
        }
        if created + timedelta(days=MERGE_DAYS) <= cutoff:
            row["merged_30d"] = int(bool(merged_at and merged_at - created <= timedelta(days=MERGE_DAYS)))
        if merged_at:
            row["log_hours_to_merge"] = round(
                math.log1p(max(0.0, (merged_at - created).total_seconds() / 3600)), 4
            )
            row["review_rounds"] = sum(
                1
                for rv in p.get("reviews", [])
                if not rv.get("bot")
                and rv.get("author") != p.get("author")
                and rv.get("state") in ("APPROVED", "CHANGES_REQUESTED", "COMMENTED")
                and (parse_ts(rv.get("at")) or merged_at) <= merged_at
            )
            # Rework only applies to changes that touch source code.
            src = source_files(p["files"])
            if src and merged_at + timedelta(days=REWORK_DAYS) <= cutoff:
                end = merged_at + timedelta(days=REWORK_DAYS)
                row["rework_14d"] = int(
                    any(
                        num != p["number"] and merged_at < when <= end
                        for f in src
                        for when, num in fixes_by_file.get(f, ())
                    )
                )
            if merged_at + timedelta(days=REWORK_DAYS) <= cutoff:
                end = merged_at + timedelta(days=REWORK_DAYS)
                row["rework_linked_14d"] = int(
                    any(merged_at < when <= end for when in linked_fix_at.get(p["number"], ()))
                )
            if merged_at + timedelta(days=REVERT_DAYS) <= cutoff:
                rv_at = reverted_at.get(p["number"])
                row["reverted_30d"] = int(bool(rv_at and rv_at <= merged_at + timedelta(days=REVERT_DAYS)))
        rows.append(row)
    return rows
