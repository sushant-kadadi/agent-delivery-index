# Agent Delivery Index

**Do AI coding agents make software delivery less stable?**

Teams have adopted coding agents faster than they can measure them. DORA's 2025
research links AI adoption to higher throughput *and* higher instability. Most
public numbers on agents report how much code they write or how often their PRs
get merged. Those are the vanity metrics. What engineering leaders need to know
is what happens **after** the merge.

The Agent Delivery Index answers that with open, weekly-updated data. It
compares pull requests written by AI agents with comparable PRs written by
people in the same open-source projects, on DORA-style outcomes:

| Outcome | Question |
|---|---|
| **Rework within 14 days** | Did the change need a follow-up fix? (Based on DORA's rework rate, but measured on PRs, not deployments) |
| Reverted within 30 days | Was it rolled back? |
| Merged within 30 days | Did it land at all? |
| Review rounds | How much reviewer effort did it take? |
| Time to merge | How long from open to merge? |

**Report:** https://sushant-kadadi.github.io/agent-delivery-index

**Read:** [One project made AI agents look terrible](https://sushant-kadadi.github.io/agent-delivery-index/posts/one-project-made-ai-agents-look-terrible.html) (December 22, 2026)

## What makes it trustworthy

- **Like-for-like comparison.** Agents get easier work than people: more docs
  and small fixes. Each agent PR is compared only with human PRs from the same
  project, of the same size and change type, touching the same code area where
  possible. The plain comparison is shown too, so you can see how misleading it
  would be.
- **Honest uncertainty.** 95% intervals show how much the answer moves when a
  whole project is left out, not just single PRs. In simulations they hold the
  true value at least 94% of the time.
- **Every label rated.** A PR is identified as agent-written by its bot account,
  a co-author trailer, an agent's description footer or its branch name. Results
  are also shown without the weakest signal.
- **No peeking.** The [hypotheses](HYPOTHESES.md) and the project list were
  fixed before any data was collected.
- **Fully reproducible.** Every number links back to the PRs behind it. The raw
  per-PR data is published with every run, and the full
  [methodology](METHODOLOGY.md) is one page.
- **Team-level only.** No individual developer is ranked or named.

## Run it yourself

```bash
pip install -e .
export GITHUB_TOKEN=...            # any token that can read public repos
adi collect astral-sh/uv --days 120
adi collect oven-sh/bun --days 120
adi analyze --raw data/raw --out site
open site/index.html
```

To measure your own organization's repositories, point `adi collect` at them.
The same comparison tells you whether agents are adding rework in your code.

One repository is enough if it has at least 20 labeled agent PRs. The margin of
error then describes that repository only, and will often be wide. See
[Uncertainty](METHODOLOGY.md#5-uncertainty).

## Use it from your AI agent

[`SKILL.md`](SKILL.md) teaches Claude Code, and other agents that read the
[Agent Skills](https://agentskills.io) format, to run the comparison and explain
it without overclaiming. For Claude Code:

```bash
git clone https://github.com/sushant-kadadi/agent-delivery-index ~/.claude/skills/agent-delivery-index
```

Then ask: *"Are AI agents adding rework in acme/api and acme/web?"*

## How it runs

[`.github/workflows/index.yml`](.github/workflows/index.yml) runs every Monday.
It collects all projects in parallel, analyzes them together, publishes the
report to GitHub Pages and saves a dated copy of the results in `results/`.

Add a project by adding a line to [`repos.txt`](repos.txt).

## Related work

- [DORA, State of AI-assisted Software Development 2025](https://dora.dev/research/2025/dora-report/)
- [DX AI Measurement Framework](https://getdx.com/research/measuring-ai-code-assistants-and-agents/)
- [AIDev dataset of agent-authored PRs](https://github.com/SAILResearch/AI_Teammates_in_SE3) (research snapshot to Aug 2025)
- [Agent Trace](https://github.com/cursor/agent-trace), an open format for AI code attribution

## License

MIT
