"""A self-contained HTML report: one file, no scripts, no network. Open it, attach it to a pull request, or archive it
beside the run. Everything that came from a case or a model is escaped."""

from __future__ import annotations

from html import escape as e

from . import stats
from .report import Comparison, SEARCH_METRICS, Scored, _search_rows

CSS = """
:root{--bg:#fff;--fg:#1d2330;--mute:#667085;--line:#e4e7ec;--card:#f8f9fb;--ok:#067647;--bad:#b42318;--mid:#b54708;--bar:#3b6fd4}
@media(prefers-color-scheme:dark){:root{--bg:#14171f;--fg:#e8eaf0;--mute:#98a2b3;--line:#2b3140;--card:#1a1e28;--ok:#47cd89;--bad:#f97066;--mid:#fdb022;--bar:#6c93ec}}
*{box-sizing:border-box}body{font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--fg);margin:0;padding:32px 20px}
main{max-width:980px;margin:0 auto}h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 10px}
.sub{color:var(--mute);margin:0 0 20px}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:12px 0}
.verdict{font-size:20px;font-weight:650}.better{color:var(--ok)}.worse{color:var(--bad)}.cant{color:var(--mid)}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:right;padding:6px 10px;border-bottom:1px solid var(--line)}
th:first-child,td:first-child{text-align:left}th{color:var(--mute);font-weight:500}tr.all td{font-weight:650}
.bar{display:inline-block;height:8px;background:var(--bar);border-radius:4px;vertical-align:middle;margin-right:6px}
.miss{padding:8px 0;border-bottom:1px solid var(--line)}.miss code,td code{font:13px ui-monospace,monospace}
.tag{display:inline-block;font-size:12px;border:1px solid var(--line);border-radius:999px;padding:0 8px;color:var(--mute);margin-right:6px}
.note{color:var(--mute);font-size:13px}dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px;margin:0;font-size:13px}dt{color:var(--mute)}
"""


def _cls(label: str) -> str:
    return {"better": "better", "worse": "worse"}.get(label, "cant")


def _meta(s: Scored) -> str:
    m, sysd = s.meta, s.meta["system"]
    items = [("system", sysd.get("name")), ("models", ", ".join(f"{k}: {v}" for k, v in sysd.items()
                                                                if k in ("embed_model", "chat_model", "model") and v) or "none"),
             ("suite", f"{m['suite']['name']} {m['suite']['version']} (digest {m['suite']['digest']})"),
             ("cases", f"{m['suite']['search_cases']} search, {m['suite']['conversations']} conversations"),
             ("run", f"{m.get('created', '?')} · harness {m.get('harness_version', '?')} · commit {m.get('git_commit') or '–'}"),
             ("machine", f"{m.get('platform', '?')} ({m.get('machine', '?')}), Python {m.get('python', '?')}"),
             ("settings", ", ".join(f"{k}={v}" for k, v in sysd.items() if k not in ("name", "embed_model", "chat_model", "model")) or "–")]
    return "<dl>" + "".join(f"<dt>{e(k)}</dt><dd>{e(str(v))}</dd>" for k, v in items) + "</dl>"


def render(scored: Scored, comparison: tuple[Scored, Comparison] | None = None) -> str:
    m = scored.meta
    out = [f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
           f"<title>{e(m['label'])}: eval report</title><style>{CSS}</style><main>",
           f"<h1>{e(m['label'])}</h1><p class=sub>{e(m['system']['name'])} on {e(m['suite']['name'])} "
           f"{e(m['suite']['version'])}</p>"]
    if comparison:
        base, c = comparison
        overall = next((v for g, mm, v in c.search if g == "all" and mm == "reciprocal_rank"), None)
        out.append("<div class=card>")
        if overall:
            out.append(f"<div class='verdict {_cls(overall.label)}'>{e(overall.label.upper())}</div>"
                       f"<div>against <b>{e(base.meta['label'])}</b>: {e(overall.note)}</div>")
        if c.ask:
            out.append(f"<p>Ask: <b class={_cls(c.ask.label)}>{e(c.ask.label)}</b> — {e(c.ask.note)}</p>")
        out.append("<table><tr><th>group</th><th>metric</th><th>verdict</th><th>change</th><th>95% interval</th></tr>")
        for g, mm, v in c.search:
            d = v.delta
            out.append(f"<tr><td>{e(g)}</td><td>{e(mm)}</td><td class={_cls(v.label)}>{e(v.label)}</td>"
                       f"<td>{d.mean:+.3f}</td><td>{d.low:+.3f} to {d.high:+.3f}</td></tr>")
        out.append("</table>")
        for n in c.notes:
            out.append(f"<p class=note>{e(n)}</p>")
        if c.moved:
            out.append("<h2>First right answer moved</h2>")
            out += [f"<div class=miss><span class=tag>{e(t)}</span>{e(k)}: {x or 'none'} → {y or 'none'}</div>"
                    for t, k, x, y in c.moved]
        out.append("</div>")

    rows = _search_rows(scored)
    if rows:
        out.append("<h2>Search</h2><div class=card><table><tr><th>tag</th><th>cases</th><th>R@1</th><th>R@5</th>"
                   "<th>MRR</th><th>nDCG@10</th><th>margin</th><th>location</th><th>traps shown</th></tr>")
        for r in rows:
            sel = [s for s in scored.search if s.scored and (r.group == "all" or s.tag == r.group)]
            loc = [s.location for s in sel if s.location is not None]
            v = r.values
            out.append(f"<tr class={'all' if r.group == 'all' else ''}><td>{e(r.group)}</td><td>{r.n}</td>"
                       f"<td>{v['recall1'].mean:.2f}</td><td>{v['recall5'].mean:.2f}</td>"
                       f"<td><span class=bar style='width:{round(60 * v['reciprocal_rank'].mean)}px'></span>"
                       f"{v['reciprocal_rank'].mean:.3f}</td><td>{v['ndcg10'].mean:.3f}</td>"
                       f"<td>{v['margin'].mean:+.3f}</td><td>{f'{sum(loc)}/{len(loc)}' if loc else '–'}</td>"
                       f"<td>{sum(len(s.absent_shown) for s in sel)}</td></tr>")
        a = rows[0].values["reciprocal_rank"]
        out.append(f"</table><p class=note>MRR {a.mean:.3f}, 95% interval {a.low:.3f} to {a.high:.3f} "
                   f"({a.n} cases in {a.clusters} independent groups; related cases are resampled together). "
                   f"Tags with few cases are descriptive only.</p></div>")
    for w in scored.meta.get("score_warnings", []):
        out.append(f"<p class=note>Warning: {e(w)}</p>")
    errors = [s for s in scored.search if s.error] + [x for x in scored.ask if x.error]
    if errors:
        out.append(f"<p class=note>{len(errors)} case(s) failed with an error and were scored as zero, "
                   "not left out.</p>")
    unsupported = [s for s in scored.search if s.unsupported]
    if unsupported:
        out.append(f"<p class=note>Not supported by this system and left out of the scores (not counted as misses): "
                   f"{len(unsupported)} search cases in {e(', '.join(sorted({s.tag for s in unsupported})))}.</p>")

    ask = [x for x in scored.ask if x.scored]
    if ask:
        first, follow = [x for x in ask if x.index == 0], [x for x in ask if x.index > 0]
        cited = [x.cited_right for x in ask if x.cited_right is not None]
        est = stats.estimate([float(x.correct) for x in ask], [x.conversation.split("#")[0] for x in ask])

        def r(xs):
            return f"{sum(x.correct for x in xs)}/{len(xs)}" if xs else "–"
        out.append(f"<h2>Ask</h2><div class=card><table><tr><th></th><th>right</th></tr>"
                   f"<tr><td>first questions</td><td>{r(first)}</td></tr><tr><td>follow-ups</td><td>{r(follow)}</td></tr>"
                   f"<tr class=all><td>all</td><td>{r(ask)}</td></tr>"
                   f"<tr><td>cites the right file</td><td>{sum(cited)}/{len(cited)}</td></tr></table>"
                   f"<p class=note>Accuracy {est.mean:.2f}, 95% interval {est.low:.2f} to {est.high:.2f} "
                   f"({est.n} turns in {est.clusters} conversations).</p></div>")
    elif scored.ask:
        out.append("<p class=note>Ask is not supported by this system (it needs a chat model).</p>")

    misses = [s for s in scored.search if s.scored and (s.reciprocal_rank < 1 or s.location is False or s.absent_shown)]
    bad = [x for x in ask if not x.correct or x.cited_right is False]
    if misses or bad:
        out.append(f"<h2>Misses ({len(misses) + len(bad)})</h2><div class=card>")
        for s in misses:
            what = f"first right answer at {s.ranks[0]}" if s.ranks else "no right answer in the results"
            extra = (", wrong page or moment" if s.location is False else "") + \
                    (f", shows <code>{e(', '.join(s.absent_shown))}</code>" if s.absent_shown else "") + \
                    (f", error: {e(s.error)}" if s.error else "")
            out.append(f"<div class=miss><span class=tag>{e(s.tag)}</span><b>{e(s.key)}</b>: {what}{extra}<br>"
                       f"<span class=note>top: {e(' | '.join(s.top) or '(nothing)')}</span></div>")
        for x in bad:
            why = (f"error: {x.error}" if x.error else
                   "repeated its last answer" if x.repeated else ("wrong" if not x.correct else "cited the wrong file"))
            out.append(f"<div class=miss><span class=tag>ask</span><b>{e(x.conversation)}#{x.index + 1}</b> "
                       f"{e(x.question)}: {why}<br><span class=note>{e(x.answer[:300])}</span></div>")
        out.append("</div>")
    out.append(f"<h2>This run</h2><div class=card>{_meta(scored)}</div></main>")
    return "".join(out)
