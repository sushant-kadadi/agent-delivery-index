import copy
import io
import re
import urllib.error
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from adi import osgap
from adi.collect import GitHubError
from adi.osgap import (
    assign_runs,
    check,
    collect_repo,
    fetch_checks,
    first_ready_version,
    linux_only_break,
    list_runs,
    match_job,
    os_only_break,
    read_jobs,
    read_pairs,
    version_result,
    why_left_out,
    workflow_files,
)

PAIRS = read_pairs("os_pairs.json")
T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
SIMPLE = [
    {
        "suite": "tests",
        "workflow": "ci.yml",
        "linux": re.compile("^linux"),
        "windows": re.compile("^windows"),
        "macos": re.compile("^macos"),
    }
]


def ts(hours=0.0):
    return (T0 + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(name, conclusion="SUCCESS", hours=0.0, status="COMPLETED", id=0):
    return {
        "databaseId": id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "startedAt": ts(hours),
    }


def result(*checks, field="final"):
    return version_result(read_jobs(list(checks), SIMPLE), field)


# --- Job pairs ---


@pytest.mark.parametrize(
    "repo, name, expected",
    [
        (
            "microsoft/vscode",
            "Linux / Electron-Unit (electron)",
            ("unit: Electron-Unit (electron)", "linux"),
        ),
        ("microsoft/vscode", "Windows / Browser-Unit", ("unit: Browser-Unit", "windows")),
        ("microsoft/vscode", "Linux / Browser-Unit (WebKit)", None),
        (
            "dotnet/aspire",
            "Tests / Package tests - Linux (Hosting, a/b.csproj) / Hosting (8-core-ubuntu-latest)",
            ("tests: Hosting", "linux"),
        ),
        (
            "dotnet/aspire",
            "Tests / No-package tests (Cli) / Cli (windows-latest)",
            ("tests: Cli", "windows"),
        ),
        ("dotnet/aspire", "Tests / Build native CLI archives / Build CLI (win-x64)", None),
        ("zed-industries/zed", "run_tests_mac", ("tests", "macos")),
        ("cline/cline", "Test (windows-latest, Node 24.x)", ("sdk: 24.x", "windows")),
        ("cline/cline", "vscode test", ("vscode", "linux")),
        ("cline/cline", "vscode test (windows-latest)", ("vscode", "windows")),
        ("llvm/llvm-project", "Build and Test macOS arm64", ("tests", "macos")),
        ("llvm/llvm-project", "Build and Test Linux AArch64", None),
        ("microsoft/PyRIT", "main-job (ubuntu-latest, 3.11, pyrit, dev_all)", ("unit tests", "linux")),
        ("microsoft/PyRIT", "main-job (windows-latest, 3.14, pyrit, dev)", ("unit tests", "windows")),
        ("webpack/webpack", "integration (windows-latest, 22.x, b)", ("integration: 22.x, b", "windows")),
        ("webpack/webpack", "integration (macos-latest, 26.x)", ("integration: 26.x", "macos")),
        ("webpack/webpack", "integration (ubuntu-latest, 10.x)", None),
        ("tursodatabase/turso", "build-native (blacksmith-4vcpu-ubuntu-2404)", ("tests", "linux")),
        (
            "tursodatabase/turso",
            "build-native (blacksmith-16vcpu-windows-2025, core)",
            ("tests: core", "windows"),
        ),
        ("pandas-dev/pandas", "ubuntu-24.04 py313", ("tests: py313", "linux")),
        ("pandas-dev/pandas", "ubuntu-24.04-arm py313", None),
        ("pandas-dev/pandas", "macos-15-intel py313", ("tests: py313", "macos")),
        ("pandas-dev/pandas", "windows-2025-vs2026 py314", ("tests: py314", "windows")),
        ("hrydgard/ppsspp", "build (clang-normal)", ("tests", "linux")),
        ("hrydgard/ppsspp", "build (macos-libretro)", None),
        ("Z3Prover/z3", "Ubuntu build - cmake - debugGcc", ("tests", "linux")),
        ("Z3Prover/z3", "Ubuntu build - cmake - releaseSTGcc", None),
        ("Z3Prover/z3", "build (x64)", ("tests", "windows")),
        ("Z3Prover/z3", "build (x86)", None),
        ("roboflow/supervision", "Pytest Run (macos-latest, 3.13, none)", ("tests: 3.13, none", "macos")),
        ("NVIDIA/Model-Optimizer", "windows", ("unit tests", "windows")),
        (
            "rescript-lang/rescript",
            "build-compiler (ubuntu-24.04, ocaml-variants.5.0.0+options,ocaml-option-static, linux-x64, x86_64...",
            ("tests", "linux"),
        ),
        ("rescript-lang/rescript", "build-compiler (ubuntu-24.04-arm, 5.5.2, linux-arm64)", None),
        (
            "BoundaryML/baml",
            "Cargo Tests / cargo test (x86_64-pc-windows-msvc)",
            ("cargo test", "windows"),
        ),
        ("BoundaryML/baml", "Cargo Tests / cargo test (x86_64-unknown-linux-musl)", None),
        ("harbor-framework/harbor", "test (ubuntu-latest)", ("tests", "linux")),
        ("harbor-framework/harbor", "Non-runtime (windows-2025)", ("tests", "windows")),
        ("reflex-dev/reflex", "unit-tests (windows-latest, 3.13)", ("unit tests: 3.13", "windows")),
        (
            "reflex-dev/reflex",
            "unit-tests (ubuntu-latest, 3.14, default, true)",
            ("unit tests: 3.14, default", "linux"),
        ),
        ("OrcaSlicer/OrcaSlicer", "Windows x64 / Unit Tests", ("unit tests", "windows")),
        ("OrcaSlicer/OrcaSlicer", "Linux x86_64 / MCP Sweep", None),
        ("podman-desktop/podman-desktop", "unit tests / windows-2025", ("unit tests", "windows")),
        ("wandb/wandb", "Unit tests · macOS / Python 3.10 · 2 of 4", ("unit tests: 3.10 · 2 of 4", "macos")),
    ],
)
def test_job_names_from_the_projects_workflows(repo, name, expected):
    assert match_job(name, PAIRS[repo]) == expected


def test_a_suite_can_span_two_workflow_files():
    assert workflow_files(PAIRS["Z3Prover/z3"]) == ["Windows.yml", "ci.yml"]
    assert workflow_files(PAIRS["cline/cline"]) == ["ext-vscode-test.yml", "sdk-test.yml"]


def test_the_plan_and_the_job_pairs_list_the_same_projects():
    plan = Path("HYPOTHESES-os-gap.md").read_text(encoding="utf-8")
    final = plan.split("**The 20 projects", 1)[1].split("\n\n|", 1)[1].split("\n\n", 1)[0]
    listed = {row.split("|")[1].strip() for row in ("|" + final).splitlines()[2:]}
    assert listed == set(PAIRS) and len(PAIRS) == 20


def test_a_suite_needs_two_systems(tmp_path):
    f = tmp_path / "pairs.json"
    f.write_text('{"o/r": [{"suite": "x", "workflow": "ci.yml", "linux": "a"}]}')
    with pytest.raises(ValueError, match="needs linux and windows or macos"):
        read_pairs(f)


# --- What counts as a failure ---


def test_passes_on_linux_and_fails_on_windows():
    r = result(run("linux"), run("windows", "FAILURE"), run("macos"))
    assert r == {"linux": "pass", "windows": "fail", "macos": "pass", "cut_short": False}
    assert os_only_break(r) == 1


def test_a_linux_failure_is_not_an_os_only_break():
    both = result(run("linux", "FAILURE"), run("windows", "FAILURE"))
    assert os_only_break(both) is None and linux_only_break(both) is None
    mirror = result(run("linux", "FAILURE"), run("windows"))
    assert os_only_break(mirror) is None and linux_only_break(mirror) == 1


def test_every_linux_shard_must_pass():
    r = result(run("linux 1"), run("linux 2", "FAILURE"), run("windows", "FAILURE"))
    assert r["linux"] == "fail"


@pytest.mark.parametrize("ending", ["CANCELLED", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED", None])
def test_stopped_jobs_are_not_failures(ending):
    r = result(run("linux"), run("windows", ending))
    assert r["linux"] is None and os_only_break(r) is None and not r["cut_short"]


def test_unfinished_and_skipped_jobs_leave_the_pr_out():
    assert result(run("linux"), run("windows", None, status="IN_PROGRESS"))["linux"] is None
    assert result(run("linux"), run("windows", "SKIPPED"))["linux"] is None
    assert result(run("linux"))["linux"] is None


def test_a_skipped_shard_does_not_hide_the_others():
    assert os_only_break(result(run("linux 1"), run("linux 2", "SKIPPED"), run("windows"))) == 0


def test_linux_stopped_because_windows_failed_is_cut_short():
    r = result(run("linux", "CANCELLED"), run("windows", "FAILURE"))
    assert r["cut_short"] and os_only_break(r) is None


def test_a_rerun_that_passes_is_flaky_and_can_be_added_back():
    checks = [run("linux"), run("windows", "SUCCESS", 2, id=9), run("windows", "FAILURE", 1, id=8)]
    assert os_only_break(result(*checks)) == 0
    assert os_only_break(result(*checks, field="first")) == 1


def test_a_job_that_passed_and_later_failed_on_the_same_commit_is_flaky_too():
    checks = [run("linux"), run("windows", "SUCCESS", 1), run("windows", "FAILURE", 2)]
    assert os_only_break(result(*checks)) == 0


def test_a_system_with_a_stopped_shard_has_not_passed():
    assert result(run("linux 1"), run("linux 2", "CANCELLED"), run("windows", "FAILURE"))["linux"] is None


def test_a_job_broken_on_the_base_branch_is_ignored():
    jobs = read_jobs([run("linux"), run("windows 1", "FAILURE"), run("windows 2")], SIMPLE)
    next(j for j in jobs if j["name"] == "windows 1")["base_failed"] = True
    assert os_only_break(version_result(jobs)) == 0
    next(j for j in jobs if j["name"] == "windows 2")["final"] = "skip"
    assert version_result(jobs)["linux"] is None  # nothing left to compare Linux with


def test_jobs_are_only_paired_with_the_same_key():
    suites = PAIRS["dotnet/aspire"]
    jobs = read_jobs(
        [
            run("Tests / T (x) / Hosting (ubuntu-latest)"),
            run("Tests / T (x) / Hosting (windows-latest)"),
            run("Tests / T (x) / WindowsOnly (windows-latest)", "FAILURE"),
            run("Tests / T (x) / LinuxOnly (ubuntu-latest)", "FAILURE"),
        ],
        suites,
    )
    assert os_only_break(version_result(jobs)) == 0


# --- Which version is judged ---


def version(hours, windows="SUCCESS", linux="SUCCESS"):
    checks = [run("linux", linux), run("windows", windows)]
    return {"sha": f"s{hours}", "at": ts(hours), "jobs": read_jobs(checks, SIMPLE)}


def pull(versions, is_draft=False, events=(), **over):
    return {
        "repo": "o/r",
        "number": 1,
        "title": "t",
        "body": "",
        "author": "ann",
        "author_type": "User",
        "head_ref": "fix",
        "head_owner": "ann",
        "base_ref": "main",
        "commit_shas": [],
        "commit_messages": [],
        "created_at": ts(0),
        "closed_at": None,
        "is_draft": is_draft,
        "draft_events": [{"event": e, "at": ts(h)} for e, h in events],
        "versions": list(versions),
        **over,
    }


def test_judges_the_first_version_not_the_fixed_one():
    v = first_ready_version(pull([version(5), version(1, "FAILURE")]))
    assert v["sha"] == "s1"


def test_a_cancelled_first_run_moves_on_to_the_next():
    v = first_ready_version(pull([version(1, "CANCELLED"), version(2, "FAILURE"), version(3)]))
    assert v["sha"] == "s2"


def test_draft_versions_are_skipped():
    """Some agents open a draft with an empty commit, which always passes."""
    versions = [version(0.1), version(3, "FAILURE"), version(9)]
    assert first_ready_version(pull(versions, events=[("ready", 5)]))["sha"] == "s3"
    assert first_ready_version(pull(versions, events=[("ready", 2)]))["sha"] == "s0.1"
    assert first_ready_version(pull(versions, is_draft=True)) is None


def test_going_back_to_draft_does_not_reset_the_start():
    versions = [version(3, "FAILURE"), version(7)]
    p = pull(versions, events=[("ready", 2), ("draft", 4), ("ready", 6)])
    assert first_ready_version(p)["sha"] == "s3"


def test_a_pr_that_started_ready_counts_from_the_start():
    versions = [version(1, "FAILURE"), version(3), version(9)]
    p = pull(versions, events=[("draft", 4), ("ready", 8)])
    assert first_ready_version(p)["sha"] == "s1"


EMPTY = {"sha": "s", "at": ts(1), "jobs": []}


@pytest.mark.parametrize(
    "reason, pr",
    [
        ("CI never ran", pull([])),
        ("still a draft", pull([version(1)], is_draft=True)),
        ("cut short", pull([version(1, "FAILURE", "CANCELLED")])),
        ("no CI jobs at all (waiting for approval or cancelled)", pull([{**EMPTY, "other_jobs": []}])),
        ("CI ran without the paired jobs", pull([{**EMPTY, "other_jobs": ["docs"]}])),
        ("paired jobs skipped", pull([version(1, "SKIPPED", "SKIPPED")])),
        ("ran on one side only", pull([version(1, "SKIPPED")])),
        ("stopped or unfinished", pull([version(1, "CANCELLED")])),
    ],
)
def test_says_why_a_pr_was_left_out(reason, pr):
    assert first_ready_version(pr) is None and why_left_out(pr) == reason


# --- Matching runs to pull requests ---


def ci_run(at=1.0, owner="ann", branch="fix", sha="x", suite="S"):
    return {"sha": sha, "branch": branch, "owner": owner, "at": ts(at), "suite_id": suite}


def test_forks_with_the_same_branch_name_are_kept_apart():
    prs = [pull([], number=1, head_owner="ann"), pull([], number=2, head_owner="bob")]
    got = assign_runs(prs, [ci_run(owner="bob")])
    assert list(got) == [2]


def test_one_branch_with_two_prs_over_time():
    prs = [pull([], number=1, closed_at=ts(5)), pull([], number=2, created_at=ts(10))]
    got = assign_runs(prs, [ci_run(1, sha="a"), ci_run(11, sha="b"), ci_run(7, sha="c")])
    assert {n: [r["sha"] for r in rs] for n, rs in got.items()} == {1: ["a"], 2: ["b"]}


def test_deleted_forks_are_matched_by_commit():
    prs = [pull([], number=n, commit_shas=[sha], head_owner="") for n, sha in ((1, "x"), (2, "y"))]
    assert list(assign_runs(prs, [ci_run(owner="", sha="x")])) == [1]
    assert list(assign_runs(prs, [ci_run(owner="", sha="y")])) == [2]


# --- GitHub's limits ---


def fake_runs(hours):
    """A fake run list with GitHub's rule of at most 1,000 results per search."""
    runs = [
        {
            "id": i,
            "head_sha": f"c{i}",
            "head_branch": "fix",
            "head_repository": {"owner": {"login": "Ann"}},
            "created_at": ts(h),
            "check_suite_node_id": f"S{i}",
        }
        for i, h in enumerate(hours)
    ]

    def get(url, token):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        a, b = q["created"][0].split("..")
        hits = [r for r in runs if a <= r["created_at"] <= b]
        n = int(q["page"][0])
        return {"total_count": len(hits), "workflow_runs": hits[:1000][(n - 1) * 100 : n * 100]}

    return get


def test_long_run_lists_are_split_by_date():
    get = fake_runs([i / 100 for i in range(3500)])
    runs = list_runs("o/r", "ci.yml", "push", T0, T0 + timedelta(days=3), "t", get, lambda *_: None)
    assert len(runs) == 3500 and runs[0]["owner"] == "ann"


def suites_reply(sizes):
    """A fake GraphQL endpoint with ``sizes`` jobs in each suite, 100 per page."""

    def post(payload, token):
        v = payload["variables"]

        def suite(id, start=0):
            left = sizes[id] - start
            names = [run(f"job {n}") for n in range(start, start + min(left, 100))]
            page = {"hasNextPage": left > 100, "endCursor": str(start + 100)}
            return {"id": id, "checkRuns": {"nodes": names, "pageInfo": page}}

        if "ids" in v:
            return {"data": {"nodes": [suite(i) if i in sizes else None for i in v["ids"]]}}
        return {"data": {"node": suite(v["id"], int(v["cursor"]))}}

    return post


def test_reads_every_page_of_jobs_and_skips_deleted_runs():
    got = fetch_checks(["a", "gone", "b"], "t", suites_reply({"a": 250, "b": 3}), lambda *_: None)
    assert {k: len(v) for k, v in got.items()} == {"a": 250, "b": 3}


def test_big_batches_are_split_when_they_time_out(monkeypatch):
    monkeypatch.setattr(osgap.time, "sleep", lambda s: None)
    reply = suites_reply({f"s{i}": 1 for i in range(15)})

    def post(payload, token):
        if len(payload["variables"].get("ids", [])) > 4:
            raise urllib.error.HTTPError("u", 502, "Bad Gateway", {}, None)
        return reply(payload, token)

    assert len(fetch_checks([f"s{i}" for i in range(15)], "t", post, lambda *_: None)) == 15


def test_a_bad_query_fails_at_once(monkeypatch):
    monkeypatch.setattr(osgap.time, "sleep", lambda s: pytest.fail("should not wait"))
    bad = {"errors": [{"message": "no such field", "extensions": {"code": "undefinedField"}}]}
    with pytest.raises(GitHubError, match="no such field"):
        fetch_checks(["a"], "t", lambda *_: bad, lambda *_: None)


def test_waits_for_the_rate_limit_without_giving_up(monkeypatch):
    slept, calls = [], []
    monkeypatch.setattr(osgap.time, "sleep", slept.append)
    reset = int((datetime.now(timezone.utc) + timedelta(minutes=30)).timestamp())
    limited = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(reset)}

    def get(url, token):
        calls.append(url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(url, 403, "rate limit", limited, io.BytesIO())
        return {"total_count": 0, "workflow_runs": []}

    assert list_runs("o/r", "ci.yml", "push", T0, T0 + timedelta(days=1), "t", get, lambda *_: None) == []
    assert len(slept) == 1 and 1700 < slept[0] < 1900


# --- The whole collector ---


def test_collects_a_project_from_start_to_finish():
    """One PR: Windows fails, then is fixed. macOS was already broken on main."""
    now = datetime.now(timezone.utc).replace(microsecond=0)

    def at(hours_ago):
        return (now - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")

    node = {
        "number": 7,
        "url": "u",
        "title": "t",
        "state": "OPEN",
        "createdAt": at(10),
        "headRefName": "fix",
        "author": {"login": "ann", "__typename": "User"},
        "isDraft": False,
        "baseRefName": "main",
        "headRepositoryOwner": {"login": "Ann"},
        "timelineItems": {"nodes": []},
    }
    suites = {
        "first": [run("linux"), run("windows", "FAILURE"), run("macos", "FAILURE")],
        "second": [run("linux"), run("windows"), run("macos", "FAILURE")],
        "main": [run("linux"), run("windows"), run("macos", "FAILURE")],
    }

    def get(url, token):
        def item(id, suite, hours_ago, branch):
            return {
                "id": id,
                "head_sha": suite,
                "head_branch": branch,
                "head_repository": {"owner": {"login": "ann"}},
                "created_at": at(hours_ago),
                "check_suite_node_id": suite,
            }

        pr = [item(1, "first", 9.9, "fix"), item(2, "second", 5, "fix")]
        runs = pr if "event=pull_request" in url else [item(3, "main", 20, "main")]
        return {"total_count": len(runs), "workflow_runs": runs}

    def post(payload, token):
        if "ids" in payload["variables"]:
            page = {"hasNextPage": False, "endCursor": None}
            ids = payload["variables"]["ids"]
            return {
                "data": {
                    "nodes": [{"id": i, "checkRuns": {"nodes": suites[i], "pageInfo": page}} for i in ids]
                }
            }
        assert "isDraft" in payload["query"]
        page = {"hasNextPage": False, "endCursor": None}
        return {"data": {"repository": {"pullRequests": {"pageInfo": page, "nodes": [node]}}}}

    prs = collect_repo("o/r", SIMPLE, token="t", get=get, post=post, log=lambda *_: None)
    assert [v["sha"] for v in prs[0]["versions"]] == ["first", "second"]
    jobs = {j["name"]: j["base_failed"] for j in prs[0]["versions"][0]["jobs"]}
    assert jobs == {"linux": None, "windows": False, "macos": True}
    r = version_result(first_ready_version(prs[0])["jobs"])
    assert r == {"linux": "pass", "windows": "fail", "macos": None, "cut_short": False}
    assert os_only_break(r) == 1
    assert collect_repo("o/r", SIMPLE, token="t", get=get, post=post, log=lambda *_: None, skip_days=2) == []


def test_the_check_does_not_reveal_outcomes():
    """The report must read the same if every pass and fail on Windows were swapped."""
    prs = [pull([version(1, "FAILURE" if i % 3 else "SUCCESS")], number=i) for i in range(60)]
    swapped = copy.deepcopy(prs)
    for p in swapped:
        for j in p["versions"][0]["jobs"]:
            if j["system"] == "windows":
                j["first"] = j["final"] = "pass" if j["final"] == "fail" else "fail"
    text = check(prs)
    assert text == check(swapped)
    assert "60 usable" in text and not re.search(r"pass|fail|break", text)


def test_the_check_names_the_jobs_that_ran_instead():
    """So a renamed job shows up instead of quietly shrinking the data."""
    text = check([pull([{**EMPTY, "other_jobs": ["tests (win)", "docs"]}])])
    assert "1 CI ran without the paired jobs" in text and "tests (win) (1)" in text
    assert "WARNING" in text
