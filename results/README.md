# Results

One file per run, plus `latest.json`. Files are kept as they were published.

**Incomplete runs.** GitHub errors stopped some projects from being collected.
Don't compare these runs with complete ones.

| Run | Missing projects |
|---|---|
| 2026-12-11 | `microsoft/vscode`, `BerriAI/litellm` |
| 2026-12-21 | `PostHog/posthog` |

Later runs list any missing projects in the file itself, under `missing_repos`.

**Older ranges are too narrow.** Files up to 2026-12-21 use an earlier way of
calculating the 95% intervals (see [Uncertainty](../METHODOLOGY.md#5-uncertainty)).
The 2026-12-22 file was recalculated the same day with the corrected one, from the
same data. Its first version is in the
[history](https://github.com/sushant-kadadi/agent-delivery-index/commits/main/results/2026-12-22.json).
