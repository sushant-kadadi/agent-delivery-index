import http.client
import json
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from adi.collect import GitHubError, fetch_repo


def node(n, days_ago):
    ts = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat().replace("+00:00", "Z")
    return {
        "number": n,
        "url": f"u{n}",
        "title": f"t{n}",
        "body": "b",
        "state": "MERGED",
        "createdAt": ts,
        "mergedAt": ts,
        "closedAt": ts,
        "headRefName": "copilot/x",
        "additions": 1,
        "deletions": 1,
        "changedFiles": 1,
        "author": {"login": "Copilot", "__typename": "Bot"},
        "mergeCommit": {"oid": "abc"},
        "labels": {"nodes": [{"name": "bug"}]},
        "files": {"nodes": [{"path": "src/a.py"}]},
        "commits": {"nodes": [{"commit": {"oid": "c1", "message": "m"}}]},
        "reviews": {
            "nodes": [
                {"state": "APPROVED", "submittedAt": ts, "author": {"login": "bob", "__typename": "User"}}
            ]
        },
    }


def test_pagination_stops_at_window():
    pages = [[node(3, 1), node(2, 5)], [node(1, 50), node(0, 200)]]
    calls = []

    def post(payload, token):
        i = len(calls)
        calls.append(payload["variables"]["cursor"])
        return {
            "data": {
                "rateLimit": {"remaining": 4000, "resetAt": "2030-01-01T00:00:00Z"},
                "repository": {
                    "pullRequests": {"pageInfo": {"hasNextPage": i == 0, "endCursor": "c"}, "nodes": pages[i]}
                },
            }
        }

    prs = fetch_repo("o/r", days=120, token="t", post=post, log=lambda *_: None)
    assert [p["number"] for p in prs] == [3, 2, 1]
    assert calls == [None, "c"]
    assert prs[0]["author"] == "Copilot" and prs[0]["author_type"] == "Bot"
    assert prs[0]["labels"] == ["bug"] and prs[0]["reviews"][0]["author"] == "bob"


OK_PAGE = {
    "data": {
        "rateLimit": {"remaining": 4000, "resetAt": "2030-01-01T00:00:00Z"},
        "repository": {
            "pullRequests": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [node(1, 1)]}
        },
    }
}


def flaky(failures, n=1):
    """A fake GitHub that fails ``n`` times, then answers."""
    calls = []

    def post(payload, token):
        calls.append(payload["variables"]["size"])
        if len(calls) <= n:
            if isinstance(failures, Exception):
                raise failures
            return failures
        return OK_PAGE

    post.calls = calls
    return post


@pytest.fixture
def waits(monkeypatch):
    slept = []
    monkeypatch.setattr("adi.collect.time.sleep", slept.append)
    return slept


@pytest.mark.parametrize(
    "failure",
    [
        urllib.error.HTTPError("u", 502, "Bad Gateway", {}, None),
        urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None),
        urllib.error.HTTPError("u", 403, "Forbidden", {"Retry-After": "30"}, None),
        urllib.error.URLError("no route"),
        http.client.IncompleteRead(b""),
        http.client.RemoteDisconnected(),
        ConnectionResetError(),
        TimeoutError(),
        json.JSONDecodeError("bad", "", 0),
        {"errors": [{"message": "Something went wrong while executing your query."}]},
        {"data": None, "errors": [{"message": "timedout"}]},
        {"data": {"repository": None}},
    ],
    ids=lambda f: type(f).__name__ if isinstance(f, Exception) else "graphql",
)
def test_temporary_errors_are_retried(failure, waits):
    prs = fetch_repo("o/r", token="t", post=flaky(failure, n=3), log=lambda *_: None)
    assert [p["number"] for p in prs] == [1]
    assert len(waits) == 3


@pytest.mark.parametrize(
    "failure",
    [
        urllib.error.HTTPError("u", 401, "Unauthorized", {}, None),
        urllib.error.HTTPError("u", 403, "Forbidden", {}, None),
        {
            "data": {"repository": None},
            "errors": [{"type": "NOT_FOUND", "message": "Could not resolve to a Repository"}],
        },
    ],
    ids=["bad token", "forbidden", "no such repo"],
)
def test_refused_requests_fail_at_once(failure, waits):
    post = flaky(failure, n=99)
    with pytest.raises(GitHubError):
        fetch_repo("o/r", token="t", post=post, log=lambda *_: None)
    assert len(post.calls) == 1 and waits == []


def test_gives_up_after_a_few_minutes(waits):
    with pytest.raises(GitHubError, match="giving up"):
        fetch_repo("o/r", token="t", post=flaky(ConnectionResetError(), n=99), log=lambda *_: None)
    assert 180 < sum(waits) < 600


def test_waits_as_long_as_github_asks(waits):
    slow_down = urllib.error.HTTPError("u", 403, "Forbidden", {"Retry-After": "45"}, None)
    fetch_repo("o/r", token="t", post=flaky(slow_down), log=lambda *_: None)
    assert waits == [45.0]
