"""familiar-eval: run, score, compare and check evals.

  familiar-eval quick                       build the testbed, run the no-model baseline, show the report
  familiar-eval testbed build DIR           write the generated testbed (corpus, cases, checksums)
  familiar-eval testbed check DIR           has anything in it changed?
  familiar-eval validate CASES.json         check a cases file before a run
  familiar-eval run DIR --system …          run a system on a testbed; writes trace.json and report.json
  familiar-eval score TRACE DIR             score a saved trace again (no model is run)
  familiar-eval compare A.json B.json       is B better than A, or can't we tell?  (--html FILE for a page)
  familiar-eval gate A.json B.json          exit 1 if B is clearly worse than A, or not comparable (for CI)
  familiar-eval show REPORT.json            print a report
  familiar-eval report REPORT.json -o F     a self-contained HTML report (--baseline A.json adds the comparison)
  familiar-eval init FOLDER                 a starter cases file for your own files
  familiar-eval fetch REPO… --out DIR       download Hugging Face datasets, pinned to a commit and checksummed
  familiar-eval from-beir SRC OUT           turn a BEIR-format retrieval dataset into a testbed
  familiar-eval import-fam REPORT.json      read a report from `fam eval --json` or `fam converse-eval --json`
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, html as html_report, hub, importers, report as rpt
from .cases import CaseError, check_against_corpus, load_conversations, load_search
from .runner import load_trace, run, save_trace, score
from .suites import build_beir, build_generated, init_cases, load_folder_suite, load_suite, verify

DEFAULT_TESTBED = "testbed"


def _system(a: argparse.Namespace):
    if a.system == "bm25":
        from .systems.bm25 import BM25
        return BM25()
    if a.system == "llama-server":
        from .systems.llama_server import DOC_PROMPT, QUERY_PROMPT, LlamaServer
        if not (a.embed_url or a.chat_url):
            raise CaseError("--system llama-server needs --embed-url (search) and, for Ask, --chat-url too.\n"
                            "  llama-server -m embeddinggemma-300m.gguf --embeddings --port 8081\n"
                            "  llama-server -m your-chat-model.gguf --port 8082")
        return LlamaServer(a.embed_url, a.chat_url, a.embed_model, a.chat_model, a.api_key,
                           a.doc_prompt or DOC_PROMPT, a.query_prompt or QUERY_PROMPT)
    if a.system == "familiar":
        from .systems.familiar_cli import FamiliarCLI
        return FamiliarCLI(a.fam)
    raise CaseError(f"unknown system {a.system!r} (bm25, llama-server, familiar)")


def _suite(a: argparse.Namespace):
    """A built testbed, or your own folder with your own cases."""
    if getattr(a, "corpus", None):
        if not a.cases:
            raise CaseError("--corpus needs --cases (a cases file; `familiar-eval init FOLDER` writes a starter)")
        return load_folder_suite(a.corpus, a.cases, getattr(a, "conversations", None))
    return load_suite(a.dir, check=not a.no_verify)


def _write_report(scored, out: Path) -> None:
    rpt.save_report(scored, out / "report.json")
    (out / "report.html").write_text(html_report.render(scored))


def cmd_testbed(a: argparse.Namespace) -> int:
    if a.action == "build":
        suite = build_generated(a.dir, a.seed)
        print(f"Built {a.dir}: {len(suite.manifest)} files, {len(suite.search)} search cases, "
              f"{sum(len(c.turns) for c in suite.conversations)} Ask turns. Digest {suite.digest} (seed {a.seed}).")
        return 0
    problems = verify(Path(a.dir))
    if problems:
        print("\n".join(problems[:20]))
        return 1
    print(f"{a.dir} matches its MANIFEST.json")
    return 0


def cmd_validate(a: argparse.Namespace) -> int:
    path = Path(a.cases)
    if "conversation" in path.name:
        n = len(load_conversations(path))
        print(f"{path}: {n} conversations, valid")
        return 0
    cases = load_search(path)
    print(f"{path}: {len(cases.cases)} cases in {len({c.tag for c in cases.cases})} tags, valid")
    corpus = Path(a.corpus) if a.corpus else (path.parent / cases.base).resolve() if cases.base else None
    if corpus and corpus.exists():
        problems = check_against_corpus(cases.cases, corpus)
        for p in problems[:30]:
            print("  " + p)
        return 1 if problems else 0
    if corpus:
        print(f"  (no folder at {corpus}, so the files the cases name were not checked)")
    return 0


def cmd_run(a: argparse.Namespace) -> int:
    suite = _suite(a)
    system = _system(a)
    label = a.label or f"{a.system}"
    try:
        trace = run(system, suite, label, set(a.tags) if a.tags else None, a.repeat, progress=lambda s: print(s, file=sys.stderr))
    finally:
        system.close()
    out = Path(a.out or f"runs/{label}")
    save_trace(trace, out / "trace.json")
    scored = score(trace, suite)
    _write_report(scored, out)
    print(rpt.summary(scored))
    print(f"\nSaved {out}/trace.json, report.json and report.html")
    return 0


def cmd_score(a: argparse.Namespace) -> int:
    trace = load_trace(Path(a.trace))
    scored = score(trace, _suite(a), verify_digest=not a.no_verify)
    out = Path(a.out) if a.out else Path(a.trace).with_name("report.json")
    rpt.save_report(scored, out)
    out.with_suffix(".html").write_text(html_report.render(scored))
    print(rpt.summary(scored))
    print(f"\nSaved {out} and {out.with_suffix('.html')}")
    return 0


def cmd_compare(a: argparse.Namespace) -> int:
    base, cand = rpt.load_report(a.baseline), rpt.load_report(a.candidate)
    c = rpt.compare(base, cand, by_tag=not a.overall)
    print(rpt.comparison_text(base, cand, c))
    if a.html:
        Path(a.html).write_text(html_report.render(cand, (base, c)))
        print(f"\nSaved {a.html}")
    return 0


def cmd_gate(a: argparse.Namespace) -> int:
    """For CI: fail when the candidate is clearly worse (the interval excludes zero), never on noise — and fail
    closed when there is nothing to judge by. A gate that passes on no comparable cases, or on runs of
    different suites, is worse than no gate: it looks like evidence and isn't."""
    base, cand = rpt.load_report(a.baseline), rpt.load_report(a.candidate)
    base_digest = base.meta.get("suite", {}).get("digest")
    cand_digest = cand.meta.get("suite", {}).get("digest")
    if base_digest != cand_digest:
        print(f"GATE FAILED: the two runs used different suites (digests {base_digest} and {cand_digest}), "
              "so they are not comparable; re-run or re-score the baseline on the candidate's suite")
        return 1
    c = rpt.compare(base, cand, by_tag=False)
    verdicts = [("search", v) for g, m, v in c.search if g == "all" and m == a.metric] + ([("ask", c.ask)] if c.ask else [])
    worse = [(n, v) for n, v in verdicts if v.label == "worse"]
    for n, v in verdicts:
        print(f"{n}: {v}")
    for note in c.notes:
        print(f"note: {note}")
    if not verdicts:
        print("GATE FAILED: no comparable cases (the reports share no scored search cases or Ask turns), "
              "so there is no evidence the candidate is not worse")
        return 1
    if worse:
        print("GATE FAILED: clearly worse than the baseline")
        return 1
    print("gate passed (not clearly worse)")
    return 0


def cmd_report(a: argparse.Namespace) -> int:
    scored = rpt.load_report(a.report)
    comparison = None
    if a.baseline:
        base = rpt.load_report(a.baseline)
        comparison = (base, rpt.compare(base, scored))
    out = Path(a.out or Path(a.report).with_suffix(".html"))
    out.write_text(html_report.render(scored, comparison))
    print(f"Saved {out}")
    return 0


def cmd_init(a: argparse.Namespace) -> int:
    n = init_cases(a.folder, a.cases)
    print(f"Wrote {a.cases} with {n} starter cases. Open it, replace each 'TODO: …' with what you would really type "
          f"to find that file, add cases, then:\n  familiar-eval run --corpus {a.folder} --cases {a.cases} --system …")
    return 0


def cmd_beir(a: argparse.Namespace) -> int:
    suite = build_beir(a.src, a.out, a.max_docs, a.max_queries, a.seed, a.split)
    print(f"Built {a.out}: {len(suite.manifest)} documents, {len(suite.search)} queries. Run it with:\n"
          f"  familiar-eval run {a.out} --system …")
    return 0


def cmd_fetch(a: argparse.Namespace) -> int:
    ask = None
    if sys.stdin.isatty() and not a.yes:
        ask = lambda question: input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    lock = hub.fetch(a.repos, a.out, revision=a.revision, include=a.include, max_mb=a.max_mb, update=a.update,
                     progress=lambda s: print(s, file=sys.stderr), confirm=ask)
    for repo in a.repos:
        e = lock[repo]
        print(f"{repo}: commit {e['revision']}, {len(e['files'])} files, licence {e['license'] or 'not stated'}")
    print(f"Lock written to {Path(a.out) / hub.LOCK}. Next: familiar-eval from-beir {a.out} testbed-name")
    return 0


def cmd_import(a: argparse.Namespace) -> int:
    scored = importers.import_fam(a.report, a.label)
    out = Path(a.out or Path(a.report).with_name(Path(a.report).stem + ".harness.json"))
    rpt.save_report(scored, out)
    print(rpt.summary(scored))
    print(f"\nSaved {out}")
    return 0


def cmd_show(a: argparse.Namespace) -> int:
    print(rpt.summary(rpt.load_report(a.report)))
    return 0


def cmd_quick(a: argparse.Namespace) -> int:
    root = Path(a.dir)
    if not (root / "MANIFEST.json").exists() or verify(root):
        build_generated(root, a.seed)
        print(f"Built the testbed in {root} (seed {a.seed}).", file=sys.stderr)
    a.system, a.label, a.out, a.tags, a.repeat, a.no_verify = "bm25", "quick-bm25", None, None, 1, False
    a.corpus = a.cases = a.conversations = None
    return cmd_run(a)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="familiar-eval", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)

    t = sub.add_parser("testbed", help="build or check the generated testbed")
    t.add_argument("action", choices=["build", "check"])
    t.add_argument("dir", nargs="?", default=DEFAULT_TESTBED)
    t.add_argument("--seed", type=int, default=1, help="same seed, same files; another seed, other facts")
    t.set_defaults(run=cmd_testbed)

    v = sub.add_parser("validate", help="check a cases file")
    v.add_argument("cases")
    v.add_argument("--corpus", help="folder to check the named files against")
    v.set_defaults(run=cmd_validate)

    r = sub.add_parser("run", help="run a system on a testbed")
    r.add_argument("dir", nargs="?", default=DEFAULT_TESTBED)
    r.add_argument("--system", default="bm25", choices=["bm25", "llama-server", "familiar"])
    r.add_argument("--fam", default="fam", help="path to Familiar's `fam` tool (--system familiar)")
    r.add_argument("--corpus", help="your own folder, instead of a testbed (needs --cases)")
    r.add_argument("--cases", help="your cases file for --corpus")
    r.add_argument("--conversations", help="your Ask conversations file for --corpus")
    r.add_argument("--label")
    r.add_argument("--out", help="folder for trace.json and report.json (default runs/<label>)")
    r.add_argument("--tags", nargs="*", help="only these tags")
    r.add_argument("--repeat", type=int, default=1, help="ask each conversation this many times (Ask is sampled)")
    r.add_argument("--no-verify", action="store_true", help="run even if the testbed was changed")
    r.add_argument("--embed-url", help="OpenAI-style embeddings server, e.g. http://127.0.0.1:8081")
    r.add_argument("--chat-url", help="OpenAI-style chat server, e.g. http://127.0.0.1:8082")
    r.add_argument("--embed-model", default="embedding")
    r.add_argument("--chat-model", default="chat")
    r.add_argument("--api-key")
    r.add_argument("--doc-prompt", help="document template, default EmbeddingGemma's: 'title: {title} | text: {text}'")
    r.add_argument("--query-prompt", help="query template, default EmbeddingGemma's: 'task: search result | query: {text}'")
    r.set_defaults(run=cmd_run)

    s = sub.add_parser("score", help="score a saved trace again, without running a model")
    s.add_argument("trace")
    s.add_argument("dir", nargs="?", default=DEFAULT_TESTBED)
    s.add_argument("--out")
    s.add_argument("--no-verify", action="store_true",
                   help="score even if the testbed changed or the trace was recorded on a different suite digest")
    s.add_argument("--corpus")
    s.add_argument("--cases")
    s.add_argument("--conversations")
    s.set_defaults(run=cmd_score)

    c = sub.add_parser("compare", help="is the candidate better than the baseline, or can't we tell?")
    c.add_argument("baseline")
    c.add_argument("candidate")
    c.add_argument("--overall", action="store_true", help="no per-tag lines")
    c.add_argument("--html", metavar="FILE", help="also write a self-contained HTML page")
    c.set_defaults(run=cmd_compare)

    g = sub.add_parser("gate", help="exit 1 if the candidate is clearly worse than the baseline, or the runs are not comparable")
    g.add_argument("baseline")
    g.add_argument("candidate")
    g.add_argument("--metric", default="reciprocal_rank", choices=list(rpt.SEARCH_METRICS))
    g.set_defaults(run=cmd_gate)

    rp = sub.add_parser("report", help="write a self-contained HTML report")
    rp.add_argument("report")
    rp.add_argument("--baseline", help="a report to compare against")
    rp.add_argument("-o", "--out")
    rp.set_defaults(run=cmd_report)

    i = sub.add_parser("init", help="write a starter cases file for your own folder")
    i.add_argument("folder")
    i.add_argument("--cases", default="my-cases.json")
    i.set_defaults(run=cmd_init)

    b = sub.add_parser("from-beir", help="turn a BEIR-format dataset into a testbed")
    b.add_argument("src")
    b.add_argument("out")
    b.add_argument("--max-docs", type=int, default=2000)
    b.add_argument("--max-queries", type=int, default=100)
    b.add_argument("--seed", type=int, default=1)
    b.add_argument("--split", default="test")
    b.set_defaults(run=cmd_beir)

    f = sub.add_parser("fetch", help="download Hugging Face datasets, pinned to a commit and checksummed")
    f.add_argument("repos", nargs="+", help="dataset names like BeIR/scifact")
    f.add_argument("--out", required=True)
    f.add_argument("--revision", help="a commit hash or branch (one dataset only); default: the locked one, else main")
    f.add_argument("--include", nargs="*", help="only files matching these patterns, e.g. 'corpus*' '*.tsv'")
    f.add_argument("--max-mb", type=int, default=hub.DEFAULT_MAX_MB, help="refuse any file larger than this")
    f.add_argument("--update", action="store_true", help="ignore the lock and take the newest commit")
    f.add_argument("--yes", action="store_true", help="don't ask about the licence (it is still printed)")
    f.set_defaults(run=cmd_fetch)

    im = sub.add_parser("import-fam", help="read a `fam eval --json` or `fam converse-eval --json` report")
    im.add_argument("report")
    im.add_argument("--label")
    im.add_argument("--out")
    im.set_defaults(run=cmd_import)

    sh = sub.add_parser("show", help="print a report")
    sh.add_argument("report")
    sh.set_defaults(run=cmd_show)

    q = sub.add_parser("quick", help="build the testbed if needed, run the no-model baseline, print the report")
    q.add_argument("dir", nargs="?", default=DEFAULT_TESTBED)
    q.add_argument("--seed", type=int, default=1)
    for name in ("embed_url", "chat_url", "api_key", "doc_prompt", "query_prompt"):
        q.set_defaults(**{name: None})
    q.set_defaults(embed_model="embedding", chat_model="chat", run=cmd_quick)

    a = p.parse_args(argv)
    try:
        return a.run(a)
    except CaseError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except FileExistsError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
