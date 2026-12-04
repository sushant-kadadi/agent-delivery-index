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
