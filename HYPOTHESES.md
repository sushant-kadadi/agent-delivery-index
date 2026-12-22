# Pre-registered hypotheses

Written on **2026-12-04**, before any data was collected. They are kept in this
file unchanged, so readers can see what we expected before we looked. Any later
change is added below with its date, and the original text stays.

## Main question

When an AI coding agent writes a pull request, is that change more or less
stable after it merges than a comparable change written by a person in the same
project?

## Hypotheses

**H1. Merge rate.** Agent PRs are merged less often than comparable human PRs.

**H2. Rework.** Merged agent PRs are followed by a fix to the same files within
14 days more often than comparable human PRs. This is our main outcome, based on
DORA's deployment rework rate.

**H3. Reverts.** Merged agent PRs are reverted within 30 days more often than
comparable human PRs. Reverts are rare, so we expect wide uncertainty here.

**H4. Review effort.** Agent PRs receive more review rounds before merge than
comparable human PRs.

**H5. Time to merge.** Agent PRs merge faster than comparable human PRs. They tend
to be narrow, and maintainers often start them on purpose.

**H6. Differences by agent.** The size of H2 differs between agents. We make no
prediction about which agent does better.

## What would change our mind

- If the matched comparison shows no difference on H2, with an uncertainty range
  that excludes a 3 percentage point increase, we will report that agents do not
  add measurable rework in these projects.
- If the plain comparison and the matched comparison disagree, we report the
  matched one and say so. Agents get different work than people, so the plain
  comparison is expected to be misleading.

## What we will not do

- Rank or name individual developers.
- Drop projects or time windows after seeing which way their results point.
  Projects are dropped only for having fewer than 20 labeled agent PRs, a rule
  set here in advance.

## Amendments

### 2026-12-05: attribution fixes after the first label audit

The first full run collected the data and printed headline numbers in the
build log. Before publishing anything, we checked the agent labels by hand
(`adi audit`) and found four labeling errors. We fixed them because they were
wrong labels, not because of what the outcome numbers showed:

1. **Agent bot accounts were missed.** GitHub's API returns app accounts
   without the `[bot]` suffix, so PRs opened by Devin's and Cursor's agents were
   counted as automation. They are now counted as agent PRs.
2. **Applied review suggestions were counted as agent work.** Commits made by
   clicking "apply suggestion" on a Copilot review, or accepting a security
   autofix, carry a Copilot or Gemini co-author line. A person still wrote the
   PR, so these no longer count.
3. **Machine accounts were counted as people.** Some projects use ordinary
   user accounts for bots (for example `robobun`, `copyberry`). Accounts that
   look like bots are now excluded from both groups.
4. **One project is a mirror.** In `openai/codex`, nearly every PR is synced from
   another repository by a bot. It drops out automatically under the 20 agent
   PR rule. It stays in the list and is shown as excluded.

We also added one breakdown that was not pre-registered, and label it as
exploratory: **delegated** agent work (a cloud or background agent did the work
from a task) vs **assisted** work (a person worked with an agent that is
credited as co-author). The audit showed these are two very different ways of
working, and most labeled agent PRs are the assisted kind.

### 2026-12-05: a second rework measure and more history per project

Two more changes after the first run, both disclosed here:

1. **The pre-registered rework measure is very broad.** In these projects about
   45% of all merged changes, human or agent, are followed by some fix PR to the
   same files within 14 days. H2 stays the main outcome exactly as written. We
   add a secondary, more precise measure: a later fix PR that explicitly cites
   the original PR (`#number` or link) within 14 days. It is reported next to
   H2, labeled as added after the first run.
2. **Busy projects hit the 3,000 PR collection cap** after only a month or two,
   which left few PRs old enough for the 30-day outcomes. The cap is raised to
   10,000 PRs per project. The 120-day window is unchanged.

The by-agent table now shows only agents with at least 100 labeled PRs. Smaller
groups gave intervals too wide to read.

### 2026-12-22: incomplete runs, results for one project and counting fixes

1. **Two published runs were missing projects, and the report didn't say so.**
   The 2026-12-11 run had no data for `microsoft/vscode` and `BerriAI/litellm`,
   and the 2026-12-21 run had none for `PostHog/posthog`. Collection failed;
   nobody chose to drop them. Collection now retries, and the report names any
   project that is still missing. The older result files are kept as published
   and listed in `results/README.md`. The complete runs are the ones to cite.
2. **Runs on one or two projects now show an interval.** It is built from the
   PRs inside those projects, and labeled that way. Results for three or more
   projects are calculated exactly as before.
3. **Three counting errors are fixed.** An outside review of the code pointed to
   the first two, and tests confirmed all three. They were fixed without seeing
   how they change the results.
   - "Reverts other/repo#12" counted as a revert of this project's #12.
   - A fix that linked to another project's PR could count as a fix of the PR
     with the same number here.
   - When a change was merged, reverted and merged again under the same title,
     the revert was pinned on the second try instead of the first.

   The definitions of the outcomes haven't changed. Reverts and the cited-fix
   measure may shift slightly from earlier runs. "Rework within 14 days", the
   main outcome, doesn't use this code.
4. **The per-PR data was missing two columns:** delegated or assisted, and the
   cited-fix measure. Without them, readers couldn't check those results.

### 2026-12-22: wider, corrected 95% intervals

**The published 95% intervals were too narrow.** They came from resampling whole
projects, which is known to understate uncertainty when there are few projects or
when a few large ones carry most of the weight. We found this while testing the
tool on small sets of projects. In simulations with the index's own project sizes,
the intervals held the true value 90-92% of the time instead of 95%.

From this date they come from leaving out one project at a time, with a margin that
allows for uneven project sizes. In the same simulations they held the true value at
least 94% of the time. The method was chosen and tested on simulated data, before
seeing what it does to the real results.

The estimates (the differences themselves) are calculated exactly as before. The
2026-12-22 results were recalculated from the same data and the same cutoff. Older
result files are kept as published, with the narrower intervals.
