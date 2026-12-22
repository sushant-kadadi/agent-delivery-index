"""SKILL.md must stay valid and keep matching the tool it describes."""

import re
import subprocess
import sys
from pathlib import Path

from test_compare import synth

from adi.compare import summarize

ROOT = Path(__file__).parent.parent
TEXT = (ROOT / "SKILL.md").read_text()
FRONT, BODY = TEXT.split("---\n", 2)[1:]


def _folded(field: str) -> str:
    """A front matter value, with folded (>-) lines joined."""
    m = re.search(rf"^{field}: (?:>-\n((?:  .*\n)+)|(.*)\n)", FRONT, re.M)
    return " ".join((m[1] or m[2]).split())


def test_front_matter_follows_the_agent_skills_rules():
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", _folded("name")) and len(_folded("name")) <= 64
    assert 0 < len(_folded("description")) <= 1024
    assert len(_folded("compatibility")) <= 500
    assert len(TEXT.splitlines()) < 500


def test_every_command_in_the_skill_exists():
    commands = re.findall(r"python3 -m adi\.cli (\w+)((?: --?[\w-]+| [\w./-]+)*)", BODY)
    assert {c for c, _ in commands} == {"collect", "audit", "analyze"}
    for command, args in commands:
        out = subprocess.run(
            [sys.executable, "-m", "adi.cli", command, "--help"], cwd=ROOT, capture_output=True, text=True
        ).stdout
        for flag in re.findall(r"--[\w-]+", args):
            assert flag in out, f"{command} has no {flag}"


def test_every_field_the_skill_reads_exists():
    summary = summarize(synth(repos=3), "2026-12-01T00:00:00+00:00")
    result = summary["all_agents"]["rework_14d"]
    assert {"all_agents", "delegated", "assisted", "by_agent"} <= summary.keys()
    assert {"rework_14d", "rework_linked_14d"} <= summary["all_agents"].keys()
    for field in (
        "effect",
        "naive_diff",
        "ci_low",
        "ci_high",
        "ci_basis",
        "agent_mean",
        "human_matched_mean",
    ):
        assert field in result and f"`{field}`" in BODY
