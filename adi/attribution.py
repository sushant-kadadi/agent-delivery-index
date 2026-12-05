"""Decide who wrote a pull request: an AI agent, a person, or routine automation.

Each decision carries a confidence tier, so results can be reported per tier:

- ``author``: the PR was opened by the agent's own bot account. Strongest signal.
- ``trailer``: a commit carries the agent's co-author trailer.
- ``marker``: the PR description carries the agent's standard footer.
- ``branch``: the head branch uses the agent's default prefix. Weakest signal,
  because people can reuse a branch name.

PRs from dependency bots (Dependabot, Renovate and similar) are "automation".
They are neither agent nor human work, and they are left out of comparisons.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

TIERS = ("author", "trailer", "marker", "branch")
TIER_RANK = {t: i for i, t in enumerate(TIERS)}

# Bot accounts that open PRs on an agent's behalf. Lowercased, without "[bot]"
# (GitHub's GraphQL API returns app logins without that suffix).
AGENT_AUTHORS = {
    "copilot": "copilot",  # GitHub Copilot coding agent
    "copilot-swe-agent": "copilot",
    "devin-ai-integration": "devin",
    "google-labs-jules": "jules",
    "claude": "claude",  # Claude GitHub app
    "cursor": "cursor",  # Cursor background agents
    "cursor-agent": "cursor",
    "openhands-agent": "openhands",
    "openhands": "openhands",
    "amazon-q-developer": "amazon-q",
    "chatgpt-codex-connector": "codex",
    "codegen-sh": "codegen",
    "sweep-ai": "sweep",
}

# Agents that work on their own from a task (cloud or background agents).
# Anything else is an agent a person works with interactively.
DELEGATED_AGENTS = {"devin", "jules", "openhands", "amazon-q", "codegen", "sweep"}

# Commit trailers that name an agent as co-author: (pattern, agent, delegated).
# Trailers from applied review suggestions or security autofixes are NOT agent
# authorship: Copilot suggestions/Autofix (175728472+Copilot), GitHub Advanced
# Security autofix (62310815) and gemini-code-assist review suggestions. They are
# skipped on purpose.
TRAILER_LINE = re.compile(r"^co-authored-by:[^\n]*$", re.I | re.M)
TRAILERS = [
    (re.compile(r"198982749\+copilot@|copilot-swe-agent", re.I), "copilot", True),
    (re.compile(r"223556219\+copilot@", re.I), "copilot", False),
    (
        re.compile(r"devin-ai-integration|noreply@cognition\.ai|co-authored-by:\s*devin\b", re.I),
        "devin",
        True,
    ),
    (re.compile(r"noreply@anthropic\.com|co-authored-by:\s*claude\b", re.I), "claude", False),
    (re.compile(r"cursoragent@cursor\.com|co-authored-by:\s*cursor\s*agent\b", re.I), "cursor", False),
    (re.compile(r"co-authored-by:.*(\bcodex\b|@openai\.com|chatgpt-codex-connector)", re.I), "codex", False),
    (re.compile(r"co-authored-by:\s*jules\b|google-labs-jules", re.I), "jules", True),
    (re.compile(r"co-authored-by:\s*openhands\b|openhands@all-hands\.dev", re.I), "openhands", True),
    (
        re.compile(r"co-authored-by:\s*gemini(?!-code-assist)\b(?!.*gemini-code-assist)", re.I),
        "gemini",
        False,
    ),
    (re.compile(r"co-authored-by:\s*aider\b", re.I), "aider", False),
]
SUGGESTION_TRAILER = re.compile(r"175728472\+copilot@|62310815\+|autofix|gemini-code-assist", re.I)

# Description footers: (pattern, agent, delegated).
MARKERS = [
    (re.compile(r"claude\.ai/code", re.I), "claude", True),  # Claude Code on the web session
    (re.compile(r"generated with \[?claude code\]?", re.I), "claude", False),
    (re.compile(r"chatgpt\.com/codex/tasks", re.I), "codex", True),
    (re.compile(r"app\.devin\.ai/sessions", re.I), "devin", True),
    (re.compile(r"jules\.google\.com/task", re.I), "jules", True),
    (re.compile(r"cursor\.com/(agents|background-agent)", re.I), "cursor", True),
    (re.compile(r"created by (?:github )?copilot coding agent", re.I), "copilot", True),
    (re.compile(r"generated (?:with|by) (?:gemini cli)", re.I), "gemini", False),
    (re.compile(r"generated (?:with|by) openhands", re.I), "openhands", True),
]

# Default head-branch prefixes of cloud agents.
BRANCHES = [
    (re.compile(r"^copilot/"), "copilot"),
    (re.compile(r"^codex/"), "codex"),
    (re.compile(r"^devin/"), "devin"),
    (re.compile(r"^cursor/"), "cursor"),
    (re.compile(r"^claude/"), "claude"),
    (re.compile(r"^jules[-/]"), "jules"),
    (re.compile(r"^openhands[-/]"), "openhands"),
]

AUTOMATION = re.compile(
    r"^(dependabot|renovate|renovate-bot|greenkeeper|snyk-bot|pre-commit-ci|"
    r"github-actions|mergify|allcontributors|imgbot|pyup-bot|depfu|"
    r"k8s-ci-robot|k8s-infra-cherrypick-robot)$"
    r"|bot$|-bot\b|robot|^robo",
    re.I,
)
# Machine accounts that are regular user accounts and don't look like bots by name.
MACHINE_USERS = {"copyberry"}


@dataclass(frozen=True)
class Attribution:
    group: str  # "agent", "human" or "automation"
    agent: str | None = None
    tier: str | None = None
    evidence: str = ""
    mode: str | None = None  # "delegated" (agent worked from a task) or "assisted"

    @property
    def is_agent(self) -> bool:
        return self.group == "agent"


def classify(pr: dict) -> Attribution:
    """Classify one PR.

    ``pr`` uses the normalized shape from ``adi.collect``: ``author``,
    ``author_type``, ``body``, ``head_ref`` and ``commit_messages``.

    The tier is the strongest signal found. The mode is "delegated" if any
    signal shows a cloud or background agent did the work from a task, and
    "assisted" otherwise (a person working with an agent interactively).
    """
    login = (pr.get("author") or "").lower().removesuffix("[bot]")
    signals: list[tuple[str, str, bool, str]] = []  # tier, agent, delegated, evidence
    if login in AGENT_AUTHORS:
        signals.append(("author", AGENT_AUTHORS[login], True, f"opened by {login}"))
    elif pr.get("author_type") == "Bot" or login in MACHINE_USERS or AUTOMATION.search(login):
        return Attribution("automation", evidence=f"opened by {login}")

    for msg in pr.get("commit_messages") or []:
        for line in TRAILER_LINE.findall(msg or ""):
            if SUGGESTION_TRAILER.search(line):
                continue
            for rx, agent, delegated in TRAILERS:
                if rx.search(line):
                    signals.append(("trailer", agent, delegated, line.strip()[:120]))
                    break

    body = pr.get("body") or ""
    for rx, agent, delegated in MARKERS:
        m = rx.search(body)
        if m:
            signals.append(("marker", agent, delegated, m.group(0)[:120]))

    ref = pr.get("head_ref") or ""
    for rx, agent in BRANCHES:
        if rx.search(ref):
            signals.append(("branch", agent, True, f"branch {ref.split('/')[0]}/"))

    if not signals:
        return Attribution("human")
    signals.sort(key=lambda s: TIER_RANK[s[0]])
    tier, agent, _, evidence = signals[0]
    delegated = any(d or a in DELEGATED_AGENTS for _, a, d, _ in signals)
    return Attribution("agent", agent, tier, evidence, "delegated" if delegated else "assisted")


def at_least(tier: str | None, minimum: str) -> bool:
    """True if ``tier`` is as strong as ``minimum`` or stronger."""
    return tier is not None and TIER_RANK[tier] <= TIER_RANK[minimum]
