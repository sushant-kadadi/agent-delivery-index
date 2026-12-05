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


def test_graphql_bot_logins_without_suffix():
    assert classify(pr(author="devin-ai-integration", author_type="Bot")).agent == "devin"
    a = classify(pr(author="cursor", author_type="Bot"))
    assert (a.agent, a.tier, a.mode) == ("cursor", "author", "delegated")


def test_machine_user_accounts_are_automation():
    for login in ("robobun", "copyberry", "zaniebot", "gemini-cli-robot"):
        assert classify(pr(author=login)).group == "automation", login
    assert classify(pr(author="roberto")).group == "human"


def test_applied_suggestions_are_not_agent_work():
    for trailer in (
        "Co-authored-by: Copilot Autofix powered by AI <175728472+Copilot@users.noreply.github.com>",
        "Co-authored-by: Copilot <175728472+Copilot@users.noreply.github.com>",
        "Co-authored-by: gemini-code-assist[bot] <176961590+gemini-code-assist[bot]@users.noreply.github.com>",
    ):
        assert classify(pr(commit_messages=[f"x\n\n{trailer}"])).group == "human", trailer


def test_mode_delegated_vs_assisted():
    assisted = classify(
        pr(commit_messages=["x\n\nCo-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>"])
    )
    assert (assisted.agent, assisted.mode) == ("copilot", "assisted")
    web = classify(
        pr(
            commit_messages=["x\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"],
            body="https://claude.ai/code/session_1",
        )
    )
    assert (web.tier, web.mode) == ("trailer", "delegated")
    devin = classify(
        pr(
            commit_messages=[
                "x\n\nCo-Authored-By: Devin AI <158243242+devin-ai-integration[bot]@users.noreply.github.com>"
            ]
        )
    )
    assert devin.mode == "delegated"
