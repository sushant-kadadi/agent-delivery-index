# Pre-registered study: do agent pull requests break other operating systems more often?

Draft written on **2027-01-01**, before any CI results were collected. Commit it
before the first data run. After that, leave the text alone and add dated
amendments at the bottom, as in [`HYPOTHESES.md`](HYPOTHESES.md).

**What we had seen when writing this:** the public CI configuration of the 30
projects in `repos.txt`, the number of agent and human PRs per project, and the
results the index has already published. We had not seen any CI pass or fail
results. The collector's own test run prints how much data it found, never what
passed or failed.

## Question

When a pull request passes its tests on Linux, how often does the same test suite
fail on Windows or macOS? Is that more common for PRs written by AI agents than
for comparable PRs written by people in the same project?

## Hypotheses

**O1 (main).** Among PRs that pass on Linux, agent PRs fail the same tests on
Windows or macOS more often than comparable human PRs.

**O2 (why).** The gap is larger for *delegated* agents, which mostly work in cloud
environments, than for *assisted* work on a person's own machine.

**O3 (where).** The gap is concentrated in changes that touch file paths, text
encoding, processes, shell commands or OS-specific code.

## What counts as a failure

**Which commit.** The first *ready version*: the first commit with finished CI from
the time the PR was open and not a draft. If a draft was marked ready without a new
commit, that is the last commit tested before it was marked ready. Merged PRs are
nearly always green by the end, so the final commit would hide the problem. Drafts
are skipped because some agents open a draft before writing any code.

**Which jobs.** Only *paired* jobs: the same tests run on Linux and on Windows or
macOS, for the same commit. Each system may also run a few tests of its own, and
Windows or macOS may run fewer tests than Linux. Packaging, lint and signing jobs
don't count. The job pairs for each project are listed in
[`os_pairs.json`](os_pairs.json) before outcomes are read.

**Main outcome: OS-only break.** All paired Linux jobs passed, and at least one
paired Windows or macOS job failed.

**Not a failure:**

- The job was cancelled, skipped, timed out or never started.
- The same job passed when re-run on the same commit (a flaky test).
- The same job also failed on the base branch within 24 hours before the run. Some
  projects don't run these jobs on the base branch. Their failures are kept, and the
  report says how many could not be checked.

PRs where either side has no finished result are left out and counted in the report.
Some projects cancel the Linux job as soon as the Windows one fails. Those PRs are
also left out, and counted separately as *cut short*, because this hides real
OS-only breaks.

## Checks that could prove us wrong

| Check | What it tells us |
|---|---|
| **Mirror:** Windows or macOS passed, Linux failed | If agents are worse here too, the problem is general quality, not operating systems. Linux jobs often run extra checks, so compare agents with people here, not this rate with the main one |
| **Any Linux failure** | Shows whether agents simply break more of everything |
| **Any OS-only break before merge**, not only on the first ready version | Shows whether the choice of commit drives the result |
| **Strong labels only** | Drops PRs identified as agent work only by branch name |
| **Windows and macOS separately** | They may behave differently |
| **Flaky failures added back** | Shows how much the flaky-test rule matters |

## Projects

A project qualifies if it:

1. runs the same test suite on Linux and on Windows or macOS for ordinary PRs,
   without needing a label,
2. runs those tests in GitHub Actions, so results can be read the same way, and
3. has at least 50 agent PRs and 50 human PRs with usable paired results.

**From the current list, 6 look likely to qualify:**

| Project | Agent PRs (120 days) | Human PRs | Other OS tested on PRs |
|---|---:|---:|---|
| microsoft/vscode | 7,625 | 1,893 | Windows, unit tests only |
| dotnet/aspire | 1,642 | 234 | Windows, macOS; pairs are set at run time, so confirm from job data |
| biomejs/biome | 334 | 1,292 | Windows, only when Rust code changes |
| astral-sh/ruff | 219 | 3,010 | Windows, macOS |
| zed-industries/zed | 190 | 2,438 | Windows, macOS |
| cline/cline | 169 | 1,313 | Windows, by changed path |

**Left out, and why:**

- **Too few agent PRs, assuming about half have usable results:** uv, gemini-cli,
  playwright, continue, codex, typescript-go.
- **Matching tests run outside GitHub Actions:** dotnet/runtime, bun, next.js (its main
  Linux tests run on Vercel). Possible later additions.
- **Other systems tested only after merge:** opencode.
- **Only packaging or narrow jobs on other systems:** n8n, pydantic-ai, vercel/ai,
  goose, PostHog.
- **No Windows or macOS test jobs found for ordinary PRs:** the other projects.

**Add 14 projects, for 20 in total.** Rank public projects that meet rules 1 and 2
by their number of labeled agent PRs in the last 120 days and take the top 14.
Write the list here before reading any pass or fail result:

- [ ] _14 projects to be added_

## Comparison

- Match each agent PR to human PRs as the index does now: same project, size band
  and change type, and the same top-level directory where possible.
- **Every project counts equally.** The index normally weights by number of agent
  PRs. Here VS Code would supply about three quarters of them, and the result would
  mostly describe VS Code.
- 95% intervals come from leaving out one project at a time, using the existing
  code.

**Is 20 projects enough?** We simulated the study with the index's interval code.
The assumptions: 6% of human PRs have an OS-only break, half of all PRs have usable
results, and the true gap varies between projects by 2 to 3 points. Run
[`studies/os_gap_power.py`](studies/os_gap_power.py) to repeat it.

| Design | Chance of detecting a true 3-point gap | Typical margin |
|---|---:|---:|
| 6 projects, equal weight | 25-36% | ±3.6-4.3 points |
| 15 projects, equal weight | 73-87% | ±2.0-2.3 points |
| **20 projects, equal weight** | **87-95%** | **±1.7-2.0 points** |

The 6% figure is a guess. After collection, check it on all PRs pooled together,
without splitting agent from human. If it is far off, redo this table and record
the change before looking at the split.

## What the result will mean

Decided in advance, for O1:

| Result | Conclusion |
|---|---|
| Gap is at least 3 points and the interval is above zero | **Real gap.** Publish it and start customer interviews |
| The whole interval is below 3 points | **No gap that matters.** Publish that and drop the product idea |
| Anything else | **Unclear.** Publish it as unclear. Do not use it as evidence for a product |

If the mirror check shows a gap of the same size, the conclusion is "agent PRs fail
CI more often", not "agents are weak on other operating systems".

## Known limits

- Agent work without a label counts as human, which hides part of any real gap.
- Cline removes the badges that some agents add to PR descriptions, so more of its
  agent PRs may be missed than elsewhere.
- These are popular projects that welcome agents and already test on other systems.
  Companies with weaker CI may look worse.
- Tests only catch what they cover. A low rate does not prove the code works.
- This covers Windows and macOS. It says nothing about AIX, Solaris or other
  systems.
- It measures breaks that CI **caught**. It cannot show how many reach customers.

## Amendments

### 2027-01-01: what the collector's test run showed

Before any results were collected, we tried the collector on PRs opened from about
December 11 to 18, up to 200 per project. It reported only how much data was usable.

| Project | PRs | Usable | Usable agent PRs |
|---|---:|---:|---:|
| microsoft/vscode | 200 | 129 | 124 |
| dotnet/aspire | 122 | 69 | 48 |
| astral-sh/ruff | 200 | 169 | 4 |
| zed-industries/zed | 119 | 72 | 2 |
| biomejs/biome | 57 | 28 | 5 |
| cline/cline | 36 | 3 | 3 |

1. **Three projects may miss the minimum.** Reaching 50 usable agent PRs in 120 days
   takes about 3 a week. Zed, Cline and ruff are close to that. If a project drops out,
   the next one on the ranked list replaces it, so the study still has 20.
2. **PRs whose CI never started are left out.** Maintainers often have to approve CI for
   outside contributors, and some never do. The report will show how many agent and human
   PRs were lost this way, because the two groups may not be affected equally.
