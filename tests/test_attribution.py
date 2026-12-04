from adi.attribution import at_least, classify


def pr(**kw):
    base = {
        "author": "alice",
        "author_type": "User",
        "body": "",
        "head_ref": "feature/x",
        "commit_messages": [],
    }
    base.update(kw)
    return base


def test_bot_author_is_strongest():
    a = classify(pr(author="Copilot", author_type="Bot", head_ref="copilot/fix-1"))
    assert (a.group, a.agent, a.tier) == ("agent", "copilot", "author")


def test_dependency_bots_are_automation():
    assert classify(pr(author="dependabot[bot]", author_type="Bot")).group == "automation"
    assert classify(pr(author="renovate[bot]", author_type="Bot")).group == "automation"
    assert classify(pr(author="some-app[bot]", author_type="Bot")).group == "automation"


def test_trailer_beats_marker_and_branch():
    a = classify(
        pr(
            commit_messages=["Fix race\n\nCo-Authored-By: Claude <noreply@anthropic.com>"],
            body="Generated with Claude Code",
            head_ref="codex/x",
        )
    )
    assert (a.agent, a.tier) == ("claude", "trailer")


def test_markers_and_branches():
    assert (
        classify(pr(body="🤖 Generated with [Claude Code](https://claude.com/claude-code)")).tier == "marker"
    )
    assert classify(pr(body="https://chatgpt.com/codex/tasks/task_e_123")).agent == "codex"
    b = classify(pr(head_ref="codex/add-tests"))
    assert (b.agent, b.tier) == ("codex", "branch")


def test_plain_human_and_human_coauthor():
    assert classify(pr()).group == "human"
    assert classify(pr(commit_messages=["x\n\nCo-authored-by: Bob <bob@example.com>"])).group == "human"


def test_tier_order():
    assert at_least("author", "marker") and at_least("marker", "marker")
    assert not at_least("branch", "marker") and not at_least(None, "branch")
