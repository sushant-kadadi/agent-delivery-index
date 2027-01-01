"""Fetch pull requests from GitHub's GraphQL API and normalize them.

One query returns a page of PRs with everything the analysis needs: files,
commit messages (for co-author trailers), reviews and the merge commit. That
keeps a 90-day window for a busy project to a few dozen requests.
"""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = "https://api.github.com/graphql"
BODY_LIMIT = 4000  # characters kept from each PR description
MAX_FAILURES = 8  # consecutive temporary errors before giving up on a project (about 4 minutes)

# Errors that usually clear up if we ask again: cut or refused connections and unreadable replies.
TEMPORARY_ERRORS = (
    urllib.error.URLError,
    http.client.HTTPException,
    ConnectionError,
    TimeoutError,
    json.JSONDecodeError,
)
# GitHub reports these GraphQL errors for requests that are wrong, so asking again can't help.
PERMANENT_GRAPHQL = {"NOT_FOUND", "FORBIDDEN", "INSUFFICIENT_SCOPES", "UNPROCESSABLE"}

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
        # extra fields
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


def _is_temporary(exc: Exception) -> bool:
    """True if the same request may work later. HTTP 4xx means the request itself is refused."""
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 403:  # also used for "slow down"; a plain refusal has no such header
            headers = exc.headers or {}
            return bool(headers.get("Retry-After")) or headers.get("X-RateLimit-Remaining") == "0"
        return exc.code >= 500 or exc.code in (408, 429)
    return True


def _backoff(failures: int, exc: Exception | None = None) -> float:
    """Seconds to wait: what GitHub asks for, else 2, 4, 8 ... up to 60."""
    headers = getattr(exc, "headers", None) or {}
    try:
        return min(float(headers.get("Retry-After")), 900)
    except (TypeError, ValueError):
        return min(2**failures, 60)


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
    extra: str = "",
    parse=normalize,
) -> list[dict]:
    """Return normalized PRs created in the last ``days`` days, newest first.

    ``extra`` adds GraphQL fields to each PR, and ``parse`` turns the reply into a row.
    """
    query = QUERY.replace("# extra fields", extra)
    owner, name = repo.split("/", 1)
    token = token or _token()
    since = datetime.now(timezone.utc) - timedelta(days=days)
    out: list[dict] = []
    cursor, size, failures = None, 30, 0
    while len(out) < max_prs:
        problem: Exception | None = None
        try:
            data = post(
                {"query": query, "variables": {"owner": owner, "name": name, "cursor": cursor, "size": size}},
                token,
            )
        except TEMPORARY_ERRORS as exc:
            if not _is_temporary(exc):
                raise GitHubError(f"{repo}: GitHub refused the request ({exc})") from exc
            problem = exc
        else:
            errors = data.get("errors") or []
            msg = "; ".join(e.get("message", "") for e in errors)
            if any(e.get("type") in PERMANENT_GRAPHQL for e in errors):
                raise GitHubError(f"{repo}: {msg}")
            if "rate limit" in msg.lower():
                log(f"  rate limited on {repo}, waiting 60s")
                time.sleep(60)
                continue
            if errors or not (data.get("data") or {}).get("repository"):
                # Usually a query timeout on GitHub's side, sent back with a success status.
                problem = GitHubError(msg or "empty reply")
        if problem is not None:
            failures += 1
            if failures > MAX_FAILURES:
                raise GitHubError(f"{repo}: giving up after repeated errors ({problem})") from problem
            size = max(5, size // 2)  # big pages can time out on busy repos
            log(f"  retrying {repo} with page size {size} after: {problem}")
            time.sleep(_backoff(failures, problem))
            continue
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
            out.append(parse(node, repo))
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
