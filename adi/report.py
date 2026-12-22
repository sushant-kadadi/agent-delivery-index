"""Render the public report: one static HTML page plus raw data downloads."""

from __future__ import annotations

import csv
import html
import json
import math
import re
import shutil
from pathlib import Path
from urllib.parse import quote

from .compare import describe

REPO_URL = "https://github.com/sushant-kadadi/agent-delivery-index"
CSV_FIELDS = [
    "repo",
    "number",
    "url",
    "group",
    "agent",
    "tier",
    "mode",
    "created_at",
    "merged_at",
    "lines",
    "size",
    "type",
    "area",
    "merged_30d",
    "rework_14d",
    "rework_linked_14d",
    "reverted_30d",
    "review_rounds",
    "log_hours_to_merge",
]

HELP = {
    "merged_30d": "Share of PRs merged within 30 days of being opened.",
    "rework_14d": "Pre-registered main outcome. Share of merged code changes followed by any fix PR to the same source files within 14 days. Common in busy projects, so it is a broad, noisy signal.",
    "rework_linked_14d": "Share of merged PRs followed within 14 days by a fix PR that explicitly cites them (#number or link). Rarer and more precise.",
    "reverted_30d": "Share of merged PRs reverted within 30 days.",
    "review_rounds": "Reviews from people other than the author before merge.",
    "log_hours_to_merge": "Typical time from open to merge, as a multiple of the human time (geometric mean).",
}


def _fmt_ci(eff: dict, kind: str) -> str:
    lo, hi = eff.get("ci_low"), eff.get("ci_high")
    if lo is None or hi is None:
        return eff.get("ci_note") or "no interval"
    if kind == "rate":
        text = f"95% interval {lo * 100:+.1f} to {hi * 100:+.1f} pts"
    elif kind == "log":
        text = f"95% interval {math.exp(lo):.2f}x to {math.exp(hi):.2f}x"
    else:
        text = f"95% interval {lo:+.2f} to {hi:+.2f}"
    if eff.get("ci_basis") == "prs":
        text += f" ({_projects(eff['repos'])} only)"
    return text


def _projects(n: int) -> str:
    return "1 project" if n == 1 else f"{n} projects"


def _level(eff: dict, kind: str, key: str) -> str:
    a, h = eff.get("agent_mean"), eff.get("human_matched_mean")
    if a is None:
        return ""
    if kind == "rate":
        return f"agents {a * 100:.1f}% vs comparable human PRs {h * 100:.1f}%"
    if kind == "log":
        return f"agents {math.expm1(a):.0f}h vs comparable human PRs {math.expm1(h):.0f}h (geometric mean)"
    return f"agents {a:.2f} vs comparable human PRs {h:.2f}"


def _interval_svg(eff: dict, kind: str) -> str:
    """One horizontal interval: zero line, 95% bar, point estimate."""
    e, lo, hi = eff.get("effect"), eff.get("ci_low"), eff.get("ci_high")
    if e is None:
        return ""
    lo = e if lo is None else lo
    hi = e if hi is None else hi
    span = max(abs(lo), abs(hi), abs(e), 1e-9) * 1.25
    w, h, pad = 320, 34, 10

    def x(v):
        return pad + (v + span) / (2 * span) * (w - 2 * pad)

    tip = html.escape(f"{describe(eff, kind)}; {_fmt_ci(eff, kind)}")
    return (
        f'<svg class="iv" viewBox="0 0 {w} {h}" role="img" aria-label="{tip}">'
        f"<title>{tip}</title>"
        f'<line x1="{x(0):.1f}" y1="4" x2="{x(0):.1f}" y2="{h - 4}" class="zero"/>'
        f'<line x1="{x(lo):.1f}" y1="{h / 2}" x2="{x(hi):.1f}" y2="{h / 2}" class="ci"/>'
        f'<circle cx="{x(e):.1f}" cy="{h / 2}" r="5" class="pt"/>'
        f"</svg>"
    )


def _effects_table(block: dict, outcomes: list[dict]) -> str:
    rows = []
    for o in outcomes:
        eff = block[o["key"]]
        naive = eff.get("naive_diff")
        naive_txt = describe({"effect": naive}, o["kind"]) if naive is not None else "n/a"
        rows.append(
            f"<tr><th scope=row>{o['label']}<span class=help>{HELP[o['key']]}</span></th>"
            f"<td class=big>{describe(eff, o['kind'])}<span class=sub>{_fmt_ci(eff, o['kind'])}</span>"
            f"<span class=sub>{_level(eff, o['kind'], o['key'])}</span></td>"
            f"<td>{_interval_svg(eff, o['kind'])}</td>"
            f"<td class=num>{eff['matched_agent_prs']:,} of {eff['agent_prs']:,}</td>"
            f"<td class=num>{naive_txt}</td></tr>"
        )
    return (
        "<table class=effects><thead><tr><th>Outcome</th><th>Agent vs comparable human PRs</th>"
        "<th>Estimate and 95% interval (line = no difference)</th><th>Agent PRs matched</th>"
        "<th>Unmatched difference</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def _agents_table(summary: dict) -> str:
    outs = summary["outcomes"]
    head = "".join(f"<th>{o['label']}</th>" for o in outs)
    body = []
    for name, block in sorted(summary["by_agent"].items(), key=lambda kv: -kv[1]["merged_30d"]["agent_prs"]):
        n = max(block[o["key"]]["agent_prs"] for o in outs)
        cells = "".join(
            f"<td class=num>{describe(block[o['key']], o['kind'])}"
            f"<span class=sub>{_fmt_ci(block[o['key']], o['kind']).replace('95% interval ', '')}</span></td>"
            for o in outs
        )
        body.append(f"<tr><th scope=row>{html.escape(name)}</th><td class=num>{n:,}</td>{cells}</tr>")
    if not body:
        return "<p class=empty>No agent has enough labeled PRs yet.</p>"
    return f"<table><thead><tr><th>Agent</th><th>PRs</th>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def _repos_table(summary: dict) -> str:
    body = []
    for repo, d in sorted(summary["per_repo"].items(), key=lambda kv: -kv[1]["agent"]):
        total = d["agent"] + d["human"]
        share = d["agent"] / total * 100 if total else 0
        agents = ", ".join(f"{a} {n}" for a, n in sorted(d["agents"].items(), key=lambda kv: -kv[1]))
        flag = "yes" if d["included"] else f"no (under {summary['min_agent_prs']} agent PRs)"
        body.append(
            f"<tr><th scope=row><a href='https://github.com/{html.escape(repo)}'>{html.escape(repo)}</a></th>"
            f"<td class=num>{d['agent']:,}</td><td class=num>{d['human']:,}</td>"
            f"<td class=num>{share:.1f}%</td><td>{html.escape(agents) or '-'}</td><td>{flag}</td></tr>"
        )
    return (
        "<table><thead><tr><th>Project</th><th>Agent PRs</th><th>Human PRs</th><th>Agent share</th>"
        "<th>Agents seen</th><th>In comparison</th></tr></thead><tbody>" + "".join(body) + "</tbody></table>"
    )


def headline(summary: dict) -> str:
    """One plain sentence with the main finding (hypothesis H2: rework)."""
    e = summary["all_agents"]["rework_14d"]
    if e.get("effect") is None:
        return "Not enough matched agent PRs yet to compare rework."
    pts = e["effect"] * 100
    lo, hi = e.get("ci_low"), e.get("ci_high")
    if lo is None:
        verdict = e.get("ci_note") or "no margin of error available"
    elif lo > 0:
        verdict = "a real increase, by this data"
    elif hi < 0:
        verdict = "a real decrease, by this data"
    else:
        verdict = "within the range of no difference"
    scope = f" This covers {_projects(e['repos'])} only." if e.get("ci_basis") == "prs" else ""
    direction = "more" if pts >= 0 else "less"
    return (
        f"Merged agent PRs needed a follow-up fix {abs(pts):.1f} percentage points {direction} often "
        f"than comparable human PRs ({e['agent_mean'] * 100:.1f}% vs {e['human_matched_mean'] * 100:.1f}%, "
        f"{e['matched_agent_prs']:,} agent PRs): {verdict}.{scope}"
    )


def missing_note(summary: dict) -> str:
    """Plain warning when projects are missing from this run, else an empty string."""
    missing = summary.get("missing_repos") or []
    if not missing:
        return ""
    return (
        f"Incomplete run: no data for {', '.join(missing)}. The results below leave "
        f"{'it' if len(missing) == 1 else 'them'} out, so don't compare them with complete runs."
    )


INTERVAL_FROM_PROJECTS = (
    "The 95% interval comes from leaving out one project at a time, so it shows how much the answer "
    "could move with a different set of projects."
)
INTERVAL_FROM_PRS = (
    "There are too few projects here, or one of them supplies most of the agent PRs, so the 95% "
    "interval comes from the PRs inside them. It shows how much the "
    "number could move by chance here, and says nothing about other projects. It treats PRs as "
    "independent, so the true uncertainty is probably somewhat larger."
)


def find_posts(posts_dir: str | Path) -> list[dict]:
    """The title, date and file name of each post (.html) in a folder, newest first."""
    posts = []
    for path in sorted(Path(posts_dir).glob("*.html")):
        text = path.read_text()
        title = re.search(r"<title>(.*?)</title>", text, re.S)
        date = re.search(r'<time datetime="(\d{4}-\d{2}-\d{2})"', text)
        if not title or not date:
            raise ValueError(f'{path} needs a <title> and a <time datetime="YYYY-MM-DD">')
        # The title is already HTML in the post, so it is used as it stands.
        posts.append({"file": path.name, "title": title[1].strip(), "date": date[1]})
    return sorted(posts, key=lambda p: p["date"], reverse=True)


def _posts_note(posts: list[dict]) -> str:
    if not posts:
        return ""
    links = "<br>".join(f'<a href="posts/{quote(p["file"])}">{p["title"]}</a> ({p["date"]})' for p in posts)
    return f"<p class=posts><b>Read:</b> {links}</p>"


def render(summary: dict, posts: list[dict] | None = None) -> str:
    missing = missing_note(summary)
    basis = summary["all_agents"]["rework_14d"].get("ci_basis")
    t = summary["totals"]
    tiers = ", ".join(f"{k} {v:,}" for k, v in sorted(t["by_tier"].items(), key=lambda kv: -kv[1]))
    outs = summary["outcomes"]
    return TEMPLATE.format(
        cutoff=html.escape(summary["cutoff"][:10]),
        prs=t["prs"],
        agent=t["agent"],
        human=t["human"],
        automation=t["automation"],
        tiers=html.escape(tiers or "none"),
        projects=len(summary["per_repo"]),
        included=len(summary["included_repos"]),
        min_agent=summary["min_agent_prs"],
        main=_effects_table(summary["all_agents"], outs),
        strong=_effects_table(summary["strong_labels_only"], outs),
        delegated=_effects_table(summary["delegated"], outs),
        assisted=_effects_table(summary["assisted"], outs),
        n_delegated=t.get("by_mode", {}).get("delegated", 0),
        n_assisted=t.get("by_mode", {}).get("assisted", 0),
        agents=_agents_table(summary),
        repos=_repos_table(summary),
        repo_url=REPO_URL,
        headline=html.escape(headline(summary)),
        missing=f"<p class=warn role=note><b>{html.escape(missing)}</b></p>" if missing else "",
        posts=_posts_note(posts or []),
        interval_note=INTERVAL_FROM_PRS if basis == "prs" else INTERVAL_FROM_PROJECTS,
    )


def write_site(
    summary: dict, rows: list[dict], out_dir: str | Path, posts_dir: str | Path | None = None
) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    posts = find_posts(posts_dir) if posts_dir else []
    if posts:
        (out / "posts").mkdir(exist_ok=True)
    for post in posts:
        shutil.copy(Path(posts_dir) / post["file"], out / "posts" / post["file"])
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    with (out / "prs.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    index = out / "index.html"
    index.write_text(render(summary, posts))
    return index


TEMPLATE = """<!doctype html>
<html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Agent Delivery Index</title>
<meta name=description content="Open data on whether AI coding agents make software delivery less stable, comparing agent and human pull requests on DORA outcomes.">
<style>
:root{{--bg:#fff;--fg:#1f2328;--muted:#59636e;--line:#d1d9e0;--card:#f6f8fa;--ink:#0969da;--zero:#818b98;--warn:#9a6700}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0d1117;--fg:#e6edf3;--muted:#9198a1;--line:#3d444d;--card:#151b23;--ink:#4493f8;--zero:#656c76;--warn:#d29922}}}}
*{{box-sizing:border-box}}body{{margin:0;font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--fg)}}
main{{max-width:1100px;margin:0 auto;padding:32px 20px 64px}}
h1{{font-size:30px;margin:0 0 4px}}h2{{font-size:20px;margin:40px 0 8px}}h3{{font-size:16px;margin:24px 0 4px}}
p.lede{{font-size:17px;color:var(--muted);margin:0 0 16px;max-width:760px}}
.stats{{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0}}
.stat{{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 14px;min-width:140px}}
.stat b{{display:block;font-size:22px}}.stat span{{color:var(--muted);font-size:13px}}
table{{width:100%;border-collapse:collapse;margin:8px 0 4px}}
th,td{{text-align:left;padding:10px 8px;border-bottom:1px solid var(--line);vertical-align:top}}
thead th{{font-size:12px;color:var(--muted);font-weight:600;text-transform:uppercase;letter-spacing:.03em}}
td.num{{font-variant-numeric:tabular-nums}}td.big{{font-size:18px;font-weight:600;font-variant-numeric:tabular-nums}}
.sub,.help{{display:block;font-size:12px;color:var(--muted);font-weight:400}}
svg.iv{{width:320px;max-width:100%;height:34px}}
svg .zero{{stroke:var(--zero);stroke-width:1;stroke-dasharray:3 3}}svg .ci{{stroke:var(--ink);stroke-width:2;stroke-linecap:round}}
svg .pt{{fill:var(--ink);stroke:var(--bg);stroke-width:2}}
a{{color:var(--ink)}}.note{{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px;font-size:14px}}
.warn{{border:1px solid var(--warn);border-left-width:5px;border-radius:8px;padding:12px 16px;margin:16px 0;max-width:820px}}
.empty{{color:var(--muted)}}.posts{{margin:0 0 16px}}.headline{{font-size:20px;font-weight:600;max-width:820px;margin:20px 0 8px}}footer{{margin-top:48px;color:var(--muted);font-size:13px}}
.wrap{{overflow-x:auto}}
</style></head><body><main>
<h1>Agent Delivery Index</h1>
<p class=lede>Do AI coding agents make software delivery less stable? Open, reproducible data comparing pull requests written by agents with comparable ones written by people in the same projects, on DORA-style outcomes.</p>
{missing}
<p class=headline>{headline}</p>
{posts}
<div class=stats>
<div class=stat><b>{prs:,}</b><span>pull requests analyzed</span></div>
<div class=stat><b>{agent:,}</b><span>agent-written or agent-assisted</span></div>
<div class=stat><b>{human:,}</b><span>by people</span></div>
<div class=stat><b>{included} of {projects}</b><span>projects in the comparison</span></div>
<div class=stat><b>{cutoff}</b><span>data cutoff</span></div>
</div>
<p class=note><b>How to read this.</b> Each agent PR is compared with human PRs from the same project of the same size and change type, touching the same part of the code where possible. The main number is the average difference. {interval_note} An interval that crosses the dashed line means the data can't rule out "no difference". The unmatched difference is shown only to illustrate how much the like-for-like comparison changes the picture.</p>

<h2>All agents vs comparable human PRs</h2>
<div class=wrap>{main}</div>

<h2>Delegated vs assisted</h2>
<p class=empty>Two different ways of working with agents. <b>Delegated</b> ({n_delegated:,} PRs): a cloud or background agent did the work from a task, such as Copilot's coding agent, Codex or Claude Code on the web, Devin, Jules or Cursor's background agents. <b>Assisted</b> ({n_assisted:,} PRs): a person worked with an agent in their editor or terminal and the agent is credited as co-author, such as Claude Code, Cursor or Copilot agent mode.</p>
<h3>Delegated to an agent</h3>
<div class=wrap>{delegated}</div>
<h3>Assisted by an agent</h3>
<div class=wrap>{assisted}</div>

<h2>Strongly labeled agent PRs only</h2>
<p class=empty>A check on the main result. It leaves out PRs identified only by branch name, the weakest signal.</p>
<div class=wrap>{strong}</div>

<h2>By agent</h2>
<p class=empty>Effect versus comparable human PRs, with 95% intervals. Only agents with at least 100 labeled PRs are shown. Wide intervals mean the data can't tell yet.</p>
<div class=wrap>{agents}</div>

<h2>Projects</h2>
<p class=empty>Projects need at least {min_agent} labeled agent PRs to enter the comparison, a rule set before any data was collected.</p>
<div class=wrap>{repos}</div>

<h2>What this can and can't tell you</h2>
<ul>
<li><b>Only labeled agent work counts.</b> PRs are identified from agent bot accounts, co-author trailers, agent footers and branch names ({tiers}). Applied review suggestions and security autofixes don't count as agent work. In-house bots whose purpose we can't verify are left out of both groups. Plenty of AI-assisted code carries no label and is counted as human, which shrinks any real difference toward zero.</li>
<li><b>Open source is not every company.</b> Maintainers often start agent PRs on purpose and review them closely.</li>
<li><b>Rework is measured from the code history,</b> not incident records: a later fix PR that changes the same source files within 14 days.</li>
<li><b>Matching removes differences we can see</b> (project, size, change type, area), not ones we can't, such as how hard the task was.</li>
</ul>
<p>Read the full <a href="{repo_url}/blob/main/METHODOLOGY.md">methodology</a> and the <a href="{repo_url}/blob/main/HYPOTHESES.md">hypotheses written before collecting data</a>. Download the data: <a href="prs.csv">every PR (CSV)</a>, <a href="summary.json">all results (JSON)</a>.</p>
<footer>Agent Delivery Index · team-level data only, no individual rankings · <a href="{repo_url}">source on GitHub</a></footer>
</main></body></html>
"""
