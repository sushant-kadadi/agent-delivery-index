# Methodology

This page explains how every number in the Agent Delivery Index is produced.
The code is the final word: each step below names the file that does it.

## 1. Which pull requests

For each project in [`repos.txt`](repos.txt), we collect every pull request
opened in the last 120 days (open, merged and closed without merging), up to
3,000 per project, using GitHub's public API ([`adi/collect.py`](adi/collect.py)).
For each PR we keep its files, the messages of its last 30 commits, its reviews,
labels, size and timestamps, and the first 4,000 characters of its description.

**Which projects.** The list was fixed on 2026-12-04, before any data was
collected. It holds popular, active projects across languages that accept PRs
from AI coding agents. That favors projects that are friendly to agents, so the
results describe agent work where maintainers welcome it, not everywhere.

## 2. Who wrote it

[`adi/attribution.py`](adi/attribution.py) sorts each PR into one of three
groups:

- **Agent**, with the agent's name and how we know:
  - `author`: opened by the agent's bot account (for example Copilot's coding
    agent, Devin, Jules, the Claude GitHub app). Strongest signal.
  - `trailer`: a commit has the agent as co-author (for example
    `Co-Authored-By: Claude`).
  - `marker`: the PR description has the agent's standard footer or task link
    (for example "Generated with Claude Code", a Codex task link).
  - `branch`: the branch uses the agent's default prefix (for example `codex/`,
    `copilot/`). Weakest signal.
- **Automation**: dependency and housekeeping bots such as Dependabot and
  Renovate. These are left out of all comparisons.
- **Human**: everything else.

The first matching signal wins, in the order above.

**Limitation.** Agent work with no label is counted as human. That pushes any
real difference toward zero, so the index is more likely to miss a difference
than to invent one. Where projects adopt the
[Agent Trace](https://github.com/cursor/agent-trace) attribution format, we plan
to read it as an extra signal.

## 3. Outcomes

[`adi/outcomes.py`](adi/outcomes.py) computes five outcomes per PR. They follow
DORA's software delivery metrics, applied to single changes.

| Outcome | Definition | Counted once |
|---|---|---|
| Merged within 30 days | Merged within 30 days of being opened | 30 days after opening |
| Rework within 14 days | After merge, a later fix PR changed at least one of the same source files within 14 days | 14 days after merge |
| Reverted within 30 days | A later PR reverted it within 30 days of merge | 30 days after merge |
| Review rounds | Reviews before merge from people other than the author, bots excluded | at merge |
| Time to merge | Hours from open to merge, compared on a log scale | at merge |

Details that matter:

- **A fix PR** has a fix-type title (fix, bug, regression, hotfix, revert,
  crash, broken) or a bug label. Automation PRs are never counted as fixes.
- **Source files** leave out tests, docs, changelogs, lockfiles, version files
  and CI config. Those change constantly for unrelated reasons. A PR that only
  touches those files has no rework value.
- **A revert** is a PR titled `Revert "<original title>"`, or one whose
  description or commits say `Reverts #<number>` or
  `This reverts commit <sha>` for one of the original PR's commits.
- **Right-censoring.** A PR only counts toward an outcome once that outcome's
  full window has passed before the data cutoff. Without this rule, recent PRs
  would look better just because there hasn't been time for a fix.

**Limitation.** Rework is inferred from code history, not from incident
records. A later fix to the same file may have nothing to do with the original
change. That noise applies equally to agent and human PRs, so it blurs
differences rather than creating them.

## 4. Comparing like with like

[`adi/compare.py`](adi/compare.py). Agents get different work than people:
more small fixes and docs changes. Comparing plain averages would mix up who
wrote a change with what kind of change it was.

So each agent PR is compared with human PRs that share its:

1. project,
2. size band (lines changed: up to 10, 50, 200, 1,000, or more), and
3. change type (docs, test, fix, feature, refactor, other, from the title),
4. and, where such PRs exist, the same top-level directory.

If no human PR matches on all four, the directory requirement is dropped. If
none match on the first three, that agent PR is left out, and the report shows
how many were matched.

The reported effect is the average, over matched agent PRs, of the agent PR's
outcome minus the mean outcome of its matched human PRs. In statistical terms,
it's the average effect on the treated, estimated by coarsened exact matching.

The report also shows the plain, unmatched difference. The gap between the two
shows how much the like-for-like comparison changes the picture.

## 5. Uncertainty

95% intervals come from a cluster bootstrap with 2,000 draws that resamples
whole projects. It answers "how much could this move with a different set of
projects like these?". That is more conservative than resampling single PRs,
because PRs within a project are not independent. With fewer than 3 projects,
no interval is shown.

## 6. Checks on the main result

- **Strong labels only:** the same analysis without PRs identified only by
  branch name.
- **By agent:** each agent separately (hypothesis H6).
- **Minimum size:** projects with fewer than 20 labeled agent PRs are listed
  but left out of comparisons. This rule was set before collecting data.

## 7. What is published

Every run publishes the report, every analyzed PR (`prs.csv`, with links back
to GitHub) and all results (`summary.json`). A dated copy of the results is kept
in [`results/`](results). Data is team-level only: no individual is ranked or
named, and author names are not included in the published data.

The hypotheses were written before any data was collected and are kept
unchanged in [`HYPOTHESES.md`](HYPOTHESES.md).
