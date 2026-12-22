# Methodology

This page explains how every number in the Agent Delivery Index is produced.
The code is the final word: each step below names the file that does it.

## 1. Which pull requests

For each project in [`repos.txt`](repos.txt), we collect every pull request
opened in the last 120 days (open, merged and closed without merging), up to
10,000 per project, using GitHub's public API ([`adi/collect.py`](adi/collect.py)).
For each PR we keep its files, the messages of its last 30 commits, its reviews,
labels, size and timestamps, and the first 4,000 characters of its description.

**Which projects.** The list was fixed on 2026-12-04, before any data was
collected. It holds popular, active projects across languages that accept PRs
from AI coding agents. That favors projects that are friendly to agents, so the
results describe agent work where maintainers welcome it, not everywhere.

## 2. Who wrote it

[`adi/attribution.py`](adi/attribution.py) sorts each PR into one of three
groups:

- **Agent**, with the agent's name, how we know, and how the agent was used.
- **Automation**: dependency and housekeeping bots such as Dependabot and
  Renovate, other bot accounts, and user accounts that are plainly machines
  (for example `robobun`). In-house bots whose purpose we can't verify are
  also here. All of these are left out of comparisons.
- **Human**: everything else.

**How we know** (the strongest signal found is reported):

- `author`: opened by an agent's bot account (Copilot's coding agent, Devin,
  Jules, Cursor's background agents, the Claude GitHub app and others).
- `trailer`: a commit credits an agent as co-author (for example
  `Co-Authored-By: Claude`, `Co-authored-by: Cursor Agent`, or the co-author
  line Copilot adds in agent mode).
- `marker`: the PR description has an agent's footer or task link (for example
  "Generated with Claude Code", or a Codex, Devin or Claude Code on the web task
  link).
- `branch`: the branch uses a cloud agent's default prefix (for example
  `codex/`, `copilot/`, `claude/`). Weakest signal.

**What does not count:** co-author lines added when someone applies a review
suggestion or a security autofix (Copilot suggestions and Autofix, GitHub
Advanced Security, Gemini Code Assist review suggestions). A person wrote
those PRs and accepted a suggested edit.

**How the agent was used:**

- **Delegated:** a cloud or background agent did the work from a task. Any
  signal from an agent bot account, a task link, a cloud-agent branch, or a
  co-author line from an autonomous agent (Devin, Jules, Copilot's coding agent)
  makes a PR delegated.
- **Assisted:** a person worked with an agent in their editor or terminal and
  the agent is credited as co-author.

The delegated vs assisted breakdown was added after the first label audit and
is reported as exploratory (see the amendment in
[`HYPOTHESES.md`](HYPOTHESES.md)).

**Limitation.** Agent work with no label is counted as human. That pushes any
real difference toward zero, so the index is more likely to miss a difference
than to invent one. Before each publication we check labels by hand with
`adi audit`, which prints sample PRs for every agent and signal. Where projects
adopt the [Agent Trace](https://github.com/cursor/agent-trace) attribution
format, we plan to read it as an extra signal.

## 3. Outcomes

[`adi/outcomes.py`](adi/outcomes.py) computes five outcomes per PR. They follow
DORA's software delivery metrics, applied to single changes.

| Outcome | Definition | Counted once |
|---|---|---|
| Merged within 30 days | Merged within 30 days of being opened | 30 days after opening |
| Rework within 14 days | After merge, a later fix PR changed at least one of the same source files within 14 days | 14 days after merge |
| Fix that cites the PR, within 14 days | A later fix PR that explicitly refers to this PR (`#number` or link) was merged within 14 days | 14 days after merge |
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

**Two rework measures.** "Rework within 14 days" is the pre-registered main
outcome. In busy projects, almost half of all merged changes are followed by
some fix to the same files within two weeks, so it is a broad, noisy signal.
"Fix that cites the PR" was added after the first run (see the amendment in
[`HYPOTHESES.md`](HYPOTHESES.md)). It is much rarer and much more precise: the
follow-up fix names the original PR. When the two disagree, give more weight to
the cited-fix measure.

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

Each 95% interval comes from leaving out one project at a time and measuring how
far the answer moves (a jackknife over projects). It answers "how much could this
move with a different set of projects like these?". That is more conservative than
looking at single PRs, because PRs within a project are not independent.

A few large projects supply much of the data, so the index carries the weight of
only about 10 equally large projects. The margin allows for that with Student's t.
Its degrees of freedom are the number of equally large projects that would carry
the same weight, minus one.

We checked the method by simulating projects with a known true difference: 3 to 8
projects, equal and unequal, and the index's own project sizes. The intervals held
the true value 94-99% of the time.

**Before 2026-12-22,** intervals came from a cluster bootstrap that resampled whole
projects. In the same kind of simulation it held the true value only 90-92% of the
time at the index's size, 87% with 8 projects and 64% with 3. Older result files
keep those narrower intervals. The estimates themselves were calculated the same way.

**One or two projects.** Projects can't be compared with each other when there are
only one or two, for example when you run the tool on your own repository. The same
goes for a group where one project supplies most of the agent PRs (the weight of
fewer than 2 equal projects). The interval then comes from the PRs inside those
projects: how much the agent PRs
vary, plus how much the human averages they are compared with vary. A human PR
that is the comparison for many agent PRs counts for more. The report labels
these intervals with the number of projects, such as "1 project only".

This interval answers a narrower question: "how much could this number move by
chance, here?" It says nothing about other projects. It also treats PRs as
independent, so the true uncertainty is probably somewhat larger. If fewer than
5 PRs had an outcome, or fewer than 5 did not, no interval is shown for it.

## 6. Checks on the main result

- **Strong labels only:** the same analysis without PRs identified only by
  branch name.
- **Delegated vs assisted:** each way of using agents separately
  (exploratory).
- **By agent:** each agent separately (hypothesis H6).
- **Minimum size:** projects with fewer than 20 labeled agent PRs are listed
  but left out of comparisons. This rule was set before collecting data.

## 7. Missing projects

Collection retries temporary GitHub errors for about four minutes, then tries
the whole project once more after ten. If a project still can't be collected,
the report is published without it and says so at the top, and `summary.json`
lists it under `missing_repos`. Results from an incomplete run should not be
compared with complete ones, because a few large projects carry much of the
weight. [`results/README.md`](results/README.md) lists the incomplete runs.

## 8. What is published

Every run publishes the report, every analyzed PR (`prs.csv`, with links back
to GitHub) and all results (`summary.json`). A dated copy of the results is kept
in [`results/`](results). Data is team-level only: no individual is ranked or
named, and author names are not included in the published data.

The hypotheses were written before any data was collected and are kept
unchanged in [`HYPOTHESES.md`](HYPOTHESES.md).
