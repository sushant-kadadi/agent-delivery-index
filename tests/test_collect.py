from datetime import datetime, timedelta, timezone

from adi.collect import fetch_repo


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
