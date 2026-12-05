"""Fetch pull requests from GitHub's GraphQL API and normalize them.

One query returns a page of PRs with everything the analysis needs: files,
commit messages (for co-author trailers), reviews and the merge commit. That
keeps a 90-day window for a busy project to a few dozen requests.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = "https://api.github.com/graphql"
BODY_LIMIT = 4000  # characters kept from each PR description

QUERY = """
query($owner: String!, $name: String!, $cursor: String, $size: Int!) {
  rateLimit { remaining resetAt cost }
  repository(owner: $owner, name: $name) {
    pullRequests(first: $size, after: $cursor, states: [OPEN, MERGED, CLOSED],
                 orderBy: {field: CREATED_AT, direction: DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number url title body state createdAt mergedAt closedAt headRefName
        additions deletions changedFiles
        author { login __typename }
        mergeCommit { oid }
        labels(first: 10) { nodes { name } }
        files(first: 80) { nodes { path } }
        commits(last: 30) { nodes { commit { oid message } } }
        reviews(first: 30) { nodes { state submittedAt author { login __typename } } }
      }
    }
  }
}
"""


class GitHubError(RuntimeError):
    pass


def _token() -> str:
    tok = os.environ.get("ADI_TOKEN") or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not tok:
        raise GitHubError("Set GITHUB_TOKEN (or ADI_TOKEN) to call the GitHub API.")
    return tok


def _post(payload: dict, token: str) -> dict:
    req = urllib.request.Request(
        API,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "agent-delivery-index",
        },
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read())


def normalize(node: dict, repo: str) -> dict:
    author = node.get("author") or {}
    return {
        "repo": repo,
        "number": node["number"],
        "url": node["url"],
        "title": node.get("title") or "",
        "body": (node.get("body") or "")[:BODY_LIMIT],
        "state": node["state"],
        "created_at": node["createdAt"],
        "merged_at": node.get("mergedAt"),
        "closed_at": node.get("closedAt"),
        "head_ref": node.get("headRefName") or "",
        "additions": node.get("additions") or 0,
        "deletions": node.get("deletions") or 0,
        "changed_files": node.get("changedFiles") or 0,
        "author": author.get("login") or "ghost",
        "author_type": author.get("__typename") or "User",
        "merge_commit": (node.get("mergeCommit") or {}).get("oid"),
        "labels": [n["name"] for n in (node.get("labels") or {}).get("nodes", [])],
        "files": [n["path"] for n in (node.get("files") or {}).get("nodes", [])],
        "commit_shas": [n["commit"]["oid"] for n in (node.get("commits") or {}).get("nodes", [])],
        "commit_messages": [n["commit"]["message"] for n in (node.get("commits") or {}).get("nodes", [])],
        "reviews": [
            {
                "state": r["state"],
                "at": r.get("submittedAt"),
                "author": (r.get("author") or {}).get("login") or "ghost",
                "bot": (r.get("author") or {}).get("__typename") == "Bot",
            }
            for r in (node.get("reviews") or {}).get("nodes", [])
        ],
    }


def fetch_repo(
    repo: str,
    days: int = 120,
    max_prs: int = 10000,
    token: str | None = None,
    post=_post,
    log=print,
) -> list[dict]:
    """Return normalized PRs created in the last ``days`` days, newest first."""
    owner, name = repo.split("/", 1)
    token = token or _token()
    since = datetime.now(timezone.utc) - timedelta(days=days)
    out: list[dict] = []
    cursor, size, failures = None, 30, 0
    while len(out) < max_prs:
        try:
            data = post(
                {"query": QUERY, "variables": {"owner": owner, "name": name, "cursor": cursor, "size": size}},
                token,
            )
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            failures += 1
            if failures > 6:
                raise GitHubError(f"{repo}: giving up after repeated errors ({exc})") from exc
            size = max(5, size // 2)  # big pages can time out on busy repos
            log(f"  retrying {repo} with page size {size} after: {exc}")
            time.sleep(2 * failures)
            continue
        if data.get("errors"):
            msg = "; ".join(e.get("message", "") for e in data["errors"])
            if "rate limit" in msg.lower():
                time.sleep(60)
                continue
            raise GitHubError(f"{repo}: {msg}")
        failures = 0
        rate = data["data"].get("rateLimit") or {}
        if rate.get("remaining", 1000) < 50:
            reset = datetime.fromisoformat(rate["resetAt"].replace("Z", "+00:00"))
            wait = max(0, (reset - datetime.now(timezone.utc)).total_seconds()) + 5
            log(f"  rate limit low, waiting {int(wait)}s")
            time.sleep(wait)
        page = data["data"]["repository"]["pullRequests"]
        stop = False
        for node in page["nodes"]:
            created = datetime.fromisoformat(node["createdAt"].replace("Z", "+00:00"))
            if created < since:
                stop = True
                break
            out.append(normalize(node, repo))
        if stop or not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]
    return out


def write_jsonl(rows: list[dict], path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w") as f:
        for r in rows:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")


def read_jsonl(path: str | Path) -> list[dict]:
    with Path(path).open() as f:
        return [json.loads(line) for line in f if line.strip()]
