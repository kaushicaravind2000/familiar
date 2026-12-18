"""Reports: what a run scored, how two runs compare, and how to say it in a terminal.

A report is JSON (schema_version 1): the run's metadata plus one score record per case. It carries enough to compare
two runs without the traces or the models."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import SCHEMA_VERSION, stats
from .cases import CaseError
from .runner import Scored
from .scorers.ask import AskScore
from .scorers.search import SearchScore

SEARCH_METRICS = ("reciprocal_rank", "ndcg10", "recall1", "recall5", "margin")
NAMES = {"reciprocal_rank": "MRR", "ndcg10": "nDCG@10", "recall1": "R@1", "recall5": "R@5", "margin": "margin"}
COMPARED = ("reciprocal_rank", "ndcg10", "recall1")
# Below this many independent groups an interval says almost nothing; the report says so instead of showing one.
MIN_GROUPS = 8


def save_report(scored: Scored, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"meta": scored.meta, "search": [s.to_dict() for s in scored.search],
                                "ask": [a.to_dict() for a in scored.ask]}, indent=1))


def load_report(path: str | Path) -> Scored:
    path = Path(path)
    try:
        d = json.loads(path.read_text())
    except FileNotFoundError:
        raise CaseError(f"{path}: no such report") from None
    except json.JSONDecodeError as e:
        raise CaseError(f"{path}: not JSON ({e})") from None
    version = d.get("meta", {}).get("schema_version")
    if version != SCHEMA_VERSION:
        raise CaseError(f"{path}: schema version {version}; this harness reads {SCHEMA_VERSION} "
                        "(rebuild it from its trace with `familiar-eval score`)")
    return Scored(d["meta"], [SearchScore(**s) for s in d["search"]], [AskScore(**a) for a in d["ask"]])


@dataclass
class Row:
    group: str
    n: int
    clusters: int
    values: dict[str, stats.Estimate]


def _search_rows(scored: Scored) -> list[Row]:
    rows = []
    items = [s for s in scored.search if s.scored]
    groups = [("all", items)] + [(t, [s for s in items if s.tag == t]) for t in sorted({s.tag for s in items})]
    for name, sel in groups:
        if not sel:
            continue
        cl = [s.cluster for s in sel]
        vals = {m: stats.estimate([getattr(s, m) for s in sel], cl) for m in SEARCH_METRICS}
        rows.append(Row(name, len(sel), vals["reciprocal_rank"].clusters, vals))
    return rows


def _f(x: float, signed: bool = False, d: int = 3) -> str:
    if x != x:
        return "–"
    return f"{x:+.{d}f}" if signed else f"{x:.{d}f}"


def summary(scored: Scored) -> str:
    m = scored.meta
    sysd = m["system"]
    models = ", ".join(f"{k}={v}" for k, v in sysd.items() if k in ("embed_model", "chat_model", "model") and v) or "no model"
    lines = [f"{m['label']}: {sysd['name']} ({models}) on {m['suite']['name']} {m['suite']['version']} "
             f"[{m['suite']['digest']}]", ""]
    lines += [f"warning: {w}" for w in m.get("score_warnings", [])]
    rows = _search_rows(scored)
    unsupported = [s for s in scored.search if s.unsupported]
    checks = [s for s in scored.search if not s.scored and not s.unsupported]
    if rows:
        lines += ["Search", f"{'':16}{'n':>4}  {'R@1':>5} {'R@5':>5} {'MRR':>6} {'nDCG':>6}  {'margin':>7}  location  traps"]
        for r in rows:
            sel = [s for s in scored.search if s.scored and (r.group == "all" or s.tag == r.group)]
            loc = [s.location for s in sel if s.location is not None]
            traps = sum(len(s.absent_shown) for s in sel)
            v = r.values
            lines.append(f"{r.group:16}{r.n:>4}  {v['recall1'].mean:5.2f} {v['recall5'].mean:5.2f} "
                         f"{v['reciprocal_rank'].mean:6.3f} {v['ndcg10'].mean:6.3f}  {v['margin'].mean:+7.3f}  "
                         f"{(f'{sum(loc)}/{len(loc)}' if loc else '–'):>8}  {traps:>5}")
        all_ = rows[0].values["reciprocal_rank"]
        lines.append(f"\nMRR {all_.mean:.3f}, 95% interval {all_.low:.3f} to {all_.high:.3f} "
                     f"({all_.n} cases in {all_.clusters} independent groups)")
        ms = sorted(s.ms for s in scored.search if not s.unsupported)
        if ms:
            lines.append(f"search time: median {ms[len(ms) // 2]:.0f} ms, slowest {ms[-1]:.0f} ms")
    if unsupported:
        by = sorted({s.tag for s in unsupported})
        lines.append(f"not supported by this system: {len(unsupported)} search cases ({', '.join(by)}); "
                     "left out of the scores, not counted as misses")
    if checks:
        lines.append(f"{len(checks)} cases only check what must not appear")
    errors = [s for s in scored.search if s.error] + [a for a in scored.ask if a.error]
    if errors:
        n_search = sum(1 for s in scored.search if s.error)
        n_ask = len(errors) - n_search
        parts = ([f"{n_search} search cases"] if n_search else []) + ([f"{n_ask} Ask turns"] if n_ask else [])
        lines.append(f"errors: {' and '.join(parts)} failed with an error; scored as zero, not left out")
    ask = [a for a in scored.ask if a.scored]
    if ask:
        first = [a for a in ask if a.index == 0]
        follow = [a for a in ask if a.index > 0]
        cited = [a.cited_right for a in ask if a.cited_right is not None]

        def right(xs):
            return f"{sum(a.correct for a in xs)}/{len(xs)}" if xs else "–"
        lines += ["", "Ask", f"first questions {right(first)} right · follow-ups {right(follow)} right · all {right(ask)} · "
                  f"cites the right file {sum(cited)}/{len(cited)}"]
        e = stats.estimate([float(a.correct) for a in ask], [a.conversation.split("#")[0] for a in ask])
        lines.append(f"accuracy {e.mean:.2f}, 95% interval {e.low:.2f} to {e.high:.2f} "
                     f"({e.n} turns in {e.clusters} conversations; turns of one conversation are resampled together)")
    elif scored.ask:
        lines.append("Ask: not supported by this system (needs a chat model)")
    misses = [s for s in scored.search if s.scored and (s.reciprocal_rank < 1 or s.location is False or s.absent_shown)]
    if misses:
        lines += ["", f"Not first, wrong place, or showing what it mustn't ({len(misses)}):"]
        for s in misses:
            rank = f"first right answer at {s.ranks[0]}" if s.ranks else "no right answer in the results"
            lines.append(f"  [{s.tag}] {s.key}: {rank}" + (", wrong page or moment" if s.location is False else "")
                         + (f", shows {', '.join(s.absent_shown)}" if s.absent_shown else "")
                         + (f", error: {s.error}" if s.error else ""))
            lines.append(f"      top: {' | '.join(s.top) or '(nothing)'}")
    bad = [a for a in ask if not a.correct or a.cited_right is False]
    for a in bad:
        lines.append(f"  [ask] {a.conversation}#{a.index + 1} {a.question!r}: "
                     f"{f'error: {a.error}' if a.error else 'repeated the last answer' if a.repeated else ('wrong' if not a.correct else 'cited the wrong file')}"
                     f" — {a.answer[:140]!r}")
    return "\n".join(lines)


@dataclass
class Comparison:
    search: list[tuple[str, str, stats.Verdict]]       # group, metric, verdict
    ask: stats.Verdict | None
    moved: list[tuple[str, str, int | None, int | None]]
    notes: list[str]


def compare(a: Scored, b: Scored, by_tag: bool = True) -> Comparison:
    """b against a (a is the baseline): paired by case, clustered, with a plain verdict for each metric."""
    notes = []
    if a.meta["suite"]["digest"] != b.meta["suite"]["digest"]:
        notes.append("the two runs used different suites (digests differ, so the corpus or the cases changed): "
                     "only cases present in both are compared, and the comparison may not mean what you think")
    old = {s.key: s for s in a.search if s.scored}
    pairs = [(old[s.key], s) for s in b.search if s.scored and s.key in old]
    out = []
    groups = [("all", pairs)]
    if by_tag:
        groups += [(t, [p for p in pairs if p[1].tag == t]) for t in sorted({p[1].tag for p in pairs})]
    for name, sel in groups:
        if not sel:
            continue
        cl = [p[1].cluster for p in sel]
        for m in COMPARED:
            d = stats.paired([getattr(x, m) for x, _ in sel], [getattr(y, m) for _, y in sel], cl)
            if name != "all" and d.clusters < MIN_GROUPS:
                continue
            out.append((name, m, stats.verdict(d, f"{NAMES[m]} ({name}, {d.n} cases)")))
    skipped = sorted({n for n, sel in groups[1:] if sel and len({p[1].cluster for p in sel}) < MIN_GROUPS})
    if skipped:
        notes.append(f"no interval shown for {', '.join(skipped)}: fewer than {MIN_GROUPS} independent cases, "
                     "too few to say anything")
    oa = {(x.conversation, x.index): x for x in a.ask if x.scored}
    ap = [(oa[(y.conversation, y.index)], y) for y in b.ask if y.scored and (y.conversation, y.index) in oa]
    ask = None
    if ap:
        d = stats.paired([float(x.correct) for x, _ in ap], [float(y.correct) for _, y in ap],
                         [y.conversation.split("#")[0] for _, y in ap])
        ask = stats.verdict(d, f"Ask accuracy ({d.n} turns)")
    moved = [(y.tag, y.key, x.ranks[0] if x.ranks else None, y.ranks[0] if y.ranks else None)
             for x, y in pairs if x.reciprocal_rank != y.reciprocal_rank]
    return Comparison(out, ask, moved, notes)


def comparison_text(a: Scored, b: Scored, c: Comparison) -> str:
    head = f"{b.meta['label']} against {a.meta['label']} (paired by case, 95% interval, whole groups resampled)"
    lines = [head, ""]
    overall = [v for g, m, v in c.search if g == "all" and m == "reciprocal_rank"]
    if overall:
        lines.append(f"Verdict: {overall[0].label.upper()}  —  {overall[0].note}")
    if c.ask:
        lines.append(f"Ask: {c.ask.label.upper()}  —  {c.ask.note}")
    lines.append("")
    lines += [f"  {v.label:>10}  {v.note}" for g, m, v in c.search]
    if c.moved:
        lines += ["", "First right answer moved:"] + [f"  [{t}] {k}: {x or 'none'} → {y or 'none'}" for t, k, x, y in c.moved]
    lines += ["", *[f"note: {n}" for n in c.notes]]
    return "\n".join(lines).rstrip()
