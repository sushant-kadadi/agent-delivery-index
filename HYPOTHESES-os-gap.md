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
| **Fast accounts left out** (added 2027-01-02) | Drops all human PRs from accounts that ever opened 10 or more in a day. Shows whether unlabeled agent work drives the result |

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
Write the list here before reading any pass or fail result.

**The 20 projects, chosen on 2027-01-02.** No pass or fail result had been read. Two
of the six above dropped out under a new rule, so 16 were added instead of 14. The
[2027-01-02 amendment](#2027-01-02-how-the-projects-were-chosen) explains how. Counts
are PRs opened from 2026-09-03 to 2026-12-31. "Fast" is the share of human PRs from
accounts that opened 10 or more that day.

| Project | Agent PRs | Human PRs | Fast | Other OS tested on PRs |
|---|---:|---:|---:|---|
| microsoft/vscode | 8,223 | 2,258 | 4.3% | Windows, unit tests only |
| llvm/llvm-project | 2,383 | 26,515 | 8.5% | Windows, macOS |
| dotnet/aspire | 1,637 | 259 | 9.3% | Windows, macOS |
| microsoft/PyRIT | 1,574 | 650 | 1.7% | Windows |
| webpack/webpack | 1,478 | 979 | 5.0% | Windows, macOS |
| tursodatabase/turso | 1,467 | 1,323 | 11.3% | Windows, macOS |
| pandas-dev/pandas | 1,202 | 1,016 | 1.2% | Windows, macOS |
| hrydgard/ppsspp | 984 | 189 | 0.0% | Windows, macOS |
| Z3Prover/z3 | 738 | 233 | 0.0% | Windows, macOS |
| roboflow/supervision | 656 | 262 | 12.2% | Windows, macOS |
| NVIDIA/Model-Optimizer | 621 | 850 | 16.0% | Windows, which starts only after Linux passes |
| rescript-lang/rescript | 576 | 129 | 11.6% | Windows, macOS |
| BoundaryML/baml | 575 | 826 | 18.5% | Windows |
| harbor-framework/harbor | 573 | 1,089 | 7.3% | Windows |
| reflex-dev/reflex | 505 | 625 | 5.6% | Windows |
| OrcaSlicer/OrcaSlicer | 407 | 1,885 | 4.0% | Windows, macOS |
| podman-desktop/podman-desktop | 394 | 286 | 0.0% | Windows, macOS |
| wandb/wandb | 390 | 414 | 18.1% | macOS; its Windows tests need a label |
| zed-industries/zed | 187 | 2,363 | 3.9% | Windows, macOS |
| cline/cline | 162 | 1,290 | 9.1% | Windows, by changed path |

**Reserves, in order,** if a project misses the minimum of 50 usable PRs:
pydantic/monty, BabylonJS/Babylon.js, voidzero-dev/vite-plus, github/spec-kit.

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

### 2027-01-02: how the projects were chosen

Made before any pass or fail result was read. The search used only CI setup, job names,
PR authorship and how many PRs had usable data.

**The search.** We read the workflows of 7,112 public projects with at least 5,000 stars
and activity since 2026-12-01. An automated check found 1,614 that seem to run the same
tests on Linux and on Windows or macOS. Of those, 595 had at least 400 PRs in the 120 days.
We estimated their agent PRs from six sample days, read the workflow files of the likely
ones by hand, and counted every PR for those that could make the list. To repeat it, see
[`studies/os_gap_candidates.py`](studies/os_gap_candidates.py).

**Two rules were added:**

1. **The project's main tests.** Windows or macOS must run the main test suite, or most of
   it. Testing one package, or a short hand-picked list of tests, doesn't count. Neither
   does running Windows or macOS only when a change looks specific to that system.
2. **Credible human PRs.** A project is out if more than 1 in 5 of its human PRs come from
   accounts that opened 10 or more that day. That is probably agent work without a label,
   and it would hide the gap we are looking for. We set the limit before counting the
   shares.

**Left out by rule 2:**

- From the original six: ruff (36%) and biome (21.5%).
- Ranked high enough otherwise: photocraft (51%), nsh (56%), pnpm (55%), mygo (35%),
  bb (61%), openidea (66%), fastmcp (24.5%), duplicati (21%), code-graph-rag (53%),
  agentsview (51%), react-doctor (52%), electron (32%), paseo (45%), RecompLauncher (52.5%),
  esphome (66%), freefall (44%), openai-agents-python (70%), cindy (68%).

**Left out by rule 1, among those with the most agent PRs:** gutenberg, AutoGPT, cua,
windmill, switch, lance, headroom, PraisonAI, datafusion, loopx, pollinations and gh-aw
test only a part of the project on other systems. OpenMausBot and agent-of-empires run
them only for changes that look OS-specific. qdrant runs them only after merge.

**Known weak points of the search:**

- The six-day sample was rough. Full counts differed from it by up to about two times, so
  a project that the sample placed far down the list could have been missed.
- "Fast" accounts also include people who open many small PRs by hand. A project just over
  the limit, such as duplicati or biome, may have been left out for that reason.
- For the 16 new projects, we checked job names on four dates from September to December.
  Some projects renamed their jobs during that time. The patterns cover the names we saw.

**Limits on what is collected.** The collector stops at 10,000 PRs per project. That cuts
vscode to about the last 110 days and llvm-project to about the last 40. Every project
counts equally, so this does not change their weight.

**Model-Optimizer** starts its Windows tests only after Linux passes, so it can't count
towards the mirror check.
