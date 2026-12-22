from datetime import datetime, timedelta, timezone

from adi.outcomes import build_rows, change_type, size_bucket

T0 = datetime(2026, 9, 1, tzinfo=timezone.utc)


def iso(days):
    return (T0 + timedelta(days=days)).isoformat().replace("+00:00", "Z")


def mk(n, title, files, created, merged=None, author="alice", **kw):
    p = {
        "repo": "o/r",
        "number": n,
        "url": f"https://github.com/o/r/pull/{n}",
        "title": title,
        "body": "",
        "state": "MERGED" if merged is not None else "CLOSED",
        "created_at": iso(created),
        "merged_at": iso(merged) if merged is not None else None,
        "closed_at": None,
        "head_ref": "x",
        "additions": 10,
        "deletions": 2,
        "changed_files": len(files),
        "author": author,
        "author_type": "User",
        "merge_commit": f"{n:040x}",
        "labels": [],
        "files": files,
        "commit_shas": [],
        "commit_messages": [],
        "reviews": [],
    }
    p.update(kw)
    return p


def by_num(rows):
    return {r["number"]: r for r in rows}


def test_rework_needs_a_later_fix_on_same_source_file():
    prs = [
        mk(1, "Add parser", ["src/parse.py", "CHANGELOG.md"], 0, 1),
        mk(2, "Fix parser crash", ["src/parse.py"], 3, 5),
        mk(3, "Fix typo in changelog", ["CHANGELOG.md"], 3, 4),
        mk(4, "Add other", ["src/other.py"], 0, 1),
    ]
    rows = by_num(build_rows(prs, T0 + timedelta(days=60)))
    assert rows[1]["rework_14d"] == 1
    assert rows[4]["rework_14d"] == 0


def test_fix_after_window_is_not_rework():
    prs = [mk(1, "Add parser", ["src/parse.py"], 0, 1), mk(2, "Fix parser", ["src/parse.py"], 10, 20)]
    assert by_num(build_rows(prs, T0 + timedelta(days=60)))[1]["rework_14d"] == 0


def test_right_censoring():
    prs = [mk(1, "Add parser", ["src/parse.py"], 0, 1)]
    row = build_rows(prs, T0 + timedelta(days=10))[0]
    assert row["rework_14d"] is None and row["reverted_30d"] is None and row["merged_30d"] is None
    row = build_rows(prs, T0 + timedelta(days=40))[0]
    assert row["rework_14d"] == 0 and row["reverted_30d"] == 0 and row["merged_30d"] == 1


def test_docs_only_change_has_no_rework_value():
    prs = [mk(1, "Update docs", ["docs/guide.md"], 0, 1)]
    assert build_rows(prs, T0 + timedelta(days=60))[0]["rework_14d"] is None


def test_revert_by_title_number_and_sha():
    prs = [
        mk(1, "Add cache", ["src/a.py"], 0, 1),
        mk(2, 'Revert "Add cache"', ["src/a.py"], 2, 3),
        mk(3, "Add queue", ["src/b.py"], 0, 1),
        mk(4, "Roll back queue", ["src/b.py"], 2, 4, body="Reverts #3"),
        mk(5, "Add log", ["src/c.py"], 0, 1),
        mk(6, "Undo log", ["src/c.py"], 2, 4, commit_messages=[f"This reverts commit {5:040x}."]),
        mk(7, "Add thing", ["src/d.py"], 0, 1),
    ]
    rows = by_num(build_rows(prs, T0 + timedelta(days=60)))
    assert [rows[n]["reverted_30d"] for n in (1, 3, 5, 7)] == [1, 1, 1, 0]


def test_unmerged_pr_counts_against_merge_rate():
    prs = [mk(1, "Try idea", ["src/a.py"], 0)]
    assert build_rows(prs, T0 + timedelta(days=60))[0]["merged_30d"] == 0


def test_review_rounds_exclude_author_and_bots():
    reviews = [
        {"state": "COMMENTED", "at": iso(0.5), "author": "bob", "bot": False},
        {"state": "APPROVED", "at": iso(0.6), "author": "carol", "bot": False},
        {"state": "COMMENTED", "at": iso(0.6), "author": "alice", "bot": False},
        {"state": "COMMENTED", "at": iso(0.6), "author": "coderabbitai", "bot": True},
    ]
    prs = [mk(1, "Add x", ["src/x.py"], 0, 1, reviews=reviews)]
    assert build_rows(prs, T0 + timedelta(days=60))[0]["review_rounds"] == 2


def test_strata_helpers():
    assert size_bucket(5) == "xs" and size_bucket(5000) == "xl"
    assert change_type("docs: fix typo") == "docs"
    assert change_type("Fix crash on startup") == "fix"
    assert change_type("feat(api): add pagination") == "feature"


def test_linked_rework_needs_an_explicit_reference():
    prs = [
        mk(1, "Add parser", ["src/parse.py"], 0, 1),
        mk(2, "Fix parser crash", ["src/other.py"], 3, 5, body="Follow-up to #1"),
        mk(3, "Add cache", ["src/cache.py"], 0, 1),
        mk(4, "Fix cache", ["src/cache.py"], 3, 5, body="Fixes #99"),
        mk(5, "Add lexer", ["src/lex.py"], 0, 1),
        mk(6, "Docs for lexer", ["docs/lex.md"], 3, 5, body="Describes #5"),
    ]
    rows = by_num(build_rows(prs, T0 + timedelta(days=60)))
    assert rows[1]["rework_linked_14d"] == 1
    assert rows[3]["rework_linked_14d"] == 0 and rows[3]["rework_14d"] == 1
    assert rows[5]["rework_linked_14d"] == 0  # the citing PR isn't a fix


def test_references_to_other_projects_do_not_count():
    prs = [
        mk(1, "Add parser", ["src/a.py"], 0, 1),
        mk(2, "Add lexer", ["src/b.py"], 0, 1),
        mk(3, "Clean up", ["src/c.py"], 1, 2, body="Reverts other/repo#1"),
        mk(
            4,
            "Fix z",
            ["src/d.py"],
            1,
            2,
            body="See https://github.com/other/repo/pull/1 and https://github.com/o/r/pull/2",
        ),
    ]
    rows = by_num(build_rows(prs, T0 + timedelta(days=60)))
    assert rows[1]["reverted_30d"] == 0 and rows[1]["rework_linked_14d"] == 0
    assert rows[2]["rework_linked_14d"] == 1  # the link to this project still counts


def test_references_that_name_this_project_count():
    prs = [
        mk(1, "Add parser", ["src/a.py"], 0, 1),
        mk(2, "Back out parser", ["src/a.py"], 1, 2, body="Reverts O/R#1"),
    ]
    assert by_num(build_rows(prs, T0 + timedelta(days=60)))[1]["reverted_30d"] == 1


def test_revert_belongs_to_the_first_try_not_the_second():
    prs = [
        mk(1, "Add parser", ["src/a.py"], 0, 1),
        mk(2, 'Revert "Add parser"', ["src/a.py"], 1, 2),
        mk(3, "Add parser", ["src/a.py"], 2, 3),
    ]
    rows = by_num(build_rows(prs, T0 + timedelta(days=60)))
    assert rows[1]["reverted_30d"] == 1
    assert rows[3]["reverted_30d"] == 0
