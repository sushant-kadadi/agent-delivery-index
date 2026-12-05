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

# Bot accounts that open PRs on an agent's behalf. Lowercased logins.
AGENT_AUTHORS = {
    "copilot": "copilot",  # GitHub Copilot coding agent (app: copilot-swe-agent)
    "copilot-swe-agent": "copilot",
    "copilot-swe-agent[bot]": "copilot",
    "devin-ai-integration[bot]": "devin",
    "google-labs-jules[bot]": "jules",
    "claude[bot]": "claude",
    "cursor[bot]": "cursor",
    "cursor-agent[bot]": "cursor",
    "openhands-agent": "openhands",
    "openhands[bot]": "openhands",
    "amazon-q-developer[bot]": "amazon-q",
    "codegen-sh[bot]": "codegen",
    "sweep-ai[bot]": "sweep",
}

# Commit trailers that name an agent as co-author.
TRAILERS = [
    (re.compile(r"^co-authored-by:\s*claude\b", re.I | re.M), "claude"),
    (re.compile(r"^co-authored-by:.*noreply@anthropic\.com", re.I | re.M), "claude"),
    (re.compile(r"^co-authored-by:\s*copilot\b", re.I | re.M), "copilot"),
    (re.compile(r"^co-authored-by:.*copilot.*@users\.noreply\.github\.com", re.I | re.M), "copilot"),
    (re.compile(r"^co-authored-by:\s*devin\b", re.I | re.M), "devin"),
    (re.compile(r"^co-authored-by:\s*cursor\s*agent\b", re.I | re.M), "cursor"),
    (re.compile(r"^co-authored-by:.*cursoragent@cursor\.com", re.I | re.M), "cursor"),
    (re.compile(r"^co-authored-by:\s*openhands\b", re.I | re.M), "openhands"),
    (re.compile(r"^co-authored-by:.*\bcodex\b", re.I | re.M), "codex"),
    (re.compile(r"^co-authored-by:\s*jules\b", re.I | re.M), "jules"),
    (re.compile(r"^co-authored-by:\s*gemini\b", re.I | re.M), "gemini"),
    (re.compile(r"^co-authored-by:\s*aider\b", re.I | re.M), "aider"),
]

# Standard footers that agents add to PR descriptions.
MARKERS = [
    (re.compile(r"generated with \[?claude code\]?", re.I), "claude"),
    (re.compile(r"claude\.ai/code", re.I), "claude"),
    (re.compile(r"chatgpt\.com/codex/tasks", re.I), "codex"),
    (re.compile(r"app\.devin\.ai/sessions", re.I), "devin"),
    (re.compile(r"jules\.google\.com/task", re.I), "jules"),
    (re.compile(r"cursor\.com/(agents|background-agent)", re.I), "cursor"),
    (re.compile(r"created by (?:github )?copilot coding agent", re.I), "copilot"),
    (re.compile(r"generated (?:with|by) (?:gemini cli|gemini code assist)", re.I), "gemini"),
    (re.compile(r"generated (?:with|by) openhands", re.I), "openhands"),
]

# Default head-branch prefixes.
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
    r"[a-z0-9-]*-bot|k8s-ci-robot|k8s-infra-cherrypick-robot)(\[bot\])?$",
    re.I,
)


@dataclass(frozen=True)
class Attribution:
    group: str  # "agent", "human" or "automation"
    agent: str | None = None
    tier: str | None = None
    evidence: str = ""

    @property
    def is_agent(self) -> bool:
        return self.group == "agent"


def classify(pr: dict) -> Attribution:
    """Classify one PR.

    ``pr`` uses the normalized shape from ``adi.collect``: ``author``,
    ``author_type``, ``body``, ``head_ref`` and ``commit_messages``.
    """
    login = (pr.get("author") or "").lower()
    if login in AGENT_AUTHORS:
        return Attribution("agent", AGENT_AUTHORS[login], "author", f"opened by {login}")
    if AUTOMATION.match(login) or (pr.get("author_type") == "Bot" and login not in AGENT_AUTHORS):
        return Attribution("automation", evidence=f"opened by {login}")

    for msg in pr.get("commit_messages") or []:
        for rx, agent in TRAILERS:
            m = rx.search(msg or "")
            if m:
                line = (msg or "")[m.start() :].splitlines()[0]
                return Attribution("agent", agent, "trailer", line[:120])

    body = pr.get("body") or ""
    for rx, agent in MARKERS:
        m = rx.search(body)
        if m:
            return Attribution("agent", agent, "marker", m.group(0)[:120])

    ref = pr.get("head_ref") or ""
    for rx, agent in BRANCHES:
        if rx.search(ref):
            return Attribution("agent", agent, "branch", f"branch {ref.split('/')[0]}/")

    return Attribution("human")


def at_least(tier: str | None, minimum: str) -> bool:
    """True if ``tier`` is as strong as ``minimum`` or stronger."""
    return tier is not None and TIER_RANK[tier] <= TIER_RANK[minimum]
