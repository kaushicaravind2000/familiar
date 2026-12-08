import json

from familiar_eval import report as rpt
from familiar_eval.cases import CaseError
from familiar_eval.cli import main
from familiar_eval.model import AskTrace, Hit
from familiar_eval.runner import load_trace, run, save_trace, score
from familiar_eval.suites import load_suite
from familiar_eval.systems.base import BaseSystem, Unsupported

import pytest


class Oracle(BaseSystem):
    """Knows every right answer: the highest possible score. If the pipeline can't give this 1.0, it's broken."""
    name = "oracle"
    capabilities = {"search", "ask"}
    modalities = {"text", "pdf", "office"}

    def __init__(self, suite, wrong_for=()):
        self.suite, self.wrong_for = suite, set(wrong_for)

    def index(self, corpus):
        pass

    def search(self, query):
        case = next(c for c in self.suite.search if c.q == query)
        if case.key in self.wrong_for:
            return [Hit("docs/lisbon-trip.md", 0.9), *[Hit(p, 0.5) for p in case.wanted()]]
        hits = []
        for i, (path, place) in enumerate(case.wanted().items()):
            hits.append(Hit(path, 1.0 - i * 0.1, "page" if place and place.page is not None else "file",
                            place.page if place else None))
        return hits + [Hit("docs/lisbon-trip.md", 0.1)]

    def ask(self, question, history, conversation, index):
        turn = next(t for c in self.suite.conversations if c.id == conversation.split("#")[0]
                    for i, t in enumerate(c.turns) if i == index)
        if turn.none:
            return AskTrace(conversation, index, question, "I couldn't find that in your files.")
        words = " and ".join(g[0] for g in turn.facts)
        return AskTrace(conversation, index, question, f"{words} [1]", cited_paths=list(turn.gold))


class Blind(BaseSystem):
    name = "blind"
    capabilities = {"search"}
    modalities = {"text"}

    def index(self, corpus):
        pass

    def search(self, query):
        return []


def test_a_system_that_knows_the_answers_scores_perfectly(suite):
    s = score(run(Oracle(suite), suite), suite)
    assert all(x.reciprocal_rank == 1 and x.recall1 == 1 for x in s.search if x.scored)
    assert [x.location for x in s.search if x.location is not None] == [True] * 3
    assert all(a.correct for a in s.ask if a.scored)
    assert all(a.cited_right in (True, None) for a in s.ask)


def test_what_a_system_cannot_do_is_not_scored_as_a_miss(suite):
    trace = run(Blind(), suite)                                  # text only, no Ask
    s = score(trace, suite)
    assert all(a.unsupported for a in s.ask)
    pdf = [x for x in s.search if x.tag == "pdf-page"]
    assert pdf and all(x.unsupported for x in pdf)                # a text-only system declares no pdf
    text = rpt.summary(s)
    assert "not supported by this system" in text and "Ask: not supported" in text


def test_a_crashing_case_is_recorded_and_the_run_continues(suite):
    class Flaky(Oracle):
        def search(self, query):
            if "gym" in query:
                raise RuntimeError("server fell over")
            return super().search(query)
    trace = run(Flaky(suite), suite)
    assert "server fell over" in trace.search["gym-end"].error
    assert trace.search["tea"].hits


def test_a_trace_can_be_scored_again_without_running_anything(suite, tmp_path):
    trace = run(Oracle(suite), suite, "o")
    save_trace(trace, tmp_path / "t.json")
    again = score(load_trace(tmp_path / "t.json"), suite)
    assert [x.to_dict() for x in again.search] == [x.to_dict() for x in score(trace, suite).search]


def test_old_or_foreign_reports_are_refused_with_a_way_forward(tmp_path):
    p = tmp_path / "r.json"
    p.write_text(json.dumps({"meta": {"schema_version": 0}, "search": [], "ask": []}))
    with pytest.raises(CaseError, match="schema version 0"):
        rpt.load_report(p)


def test_comparison_gives_a_verdict_and_names_what_moved(suite):
    good = score(run(Oracle(suite), suite, "good"), suite)
    bad = score(run(Oracle(suite, wrong_for={"tea", "coffee", "salary", "vitamin", "lisbon", "db-owner", "ticket"}),
                    suite, "bad"), suite)
    c = rpt.compare(good, bad)
    overall = next(v for g, m, v in c.search if g == "all" and m == "reciprocal_rank")
    assert overall.label == "worse"
    assert {k for _, k, _, _ in c.moved} >= {"tea", "coffee"}
    same = rpt.compare(good, good)
    assert next(v for g, m, v in same.search if g == "all" and m == "reciprocal_rank").note.endswith("identical on every case")
    text = rpt.comparison_text(good, bad, c)
    assert "Verdict: WORSE" in text and "fewer than 8 independent cases" in text    # small tags get no interval


def test_ask_comparison_resamples_whole_conversations(suite):
    a = score(run(Oracle(suite), suite, "a"), suite)
    c = rpt.compare(a, a)
    assert c.ask is not None and "identical" in c.ask.note


def test_the_cli_end_to_end(tmp_path, capsys):
    tb, out = str(tmp_path / "tb"), tmp_path / "runs"
    assert main(["testbed", "build", tb]) == 0
    assert main(["testbed", "check", tb]) == 0
    assert main(["run", tb, "--system", "bm25", "--label", "a", "--out", str(out / "a")]) == 0
    assert main(["run", tb, "--system", "bm25", "--label", "b", "--out", str(out / "b"), "--tags", "exact"]) == 0
    assert main(["score", str(out / "a/trace.json"), tb, "--out", str(out / "a2.json")]) == 0
    assert (out / "a2.json").read_text() == (out / "a/report.json").read_text()
    assert main(["compare", str(out / "a/report.json"), str(out / "b/report.json")]) == 0
    assert "Verdict" in capsys.readouterr().out
    (tmp_path / "tb/corpus/docs/lisbon-trip.md").write_text("edited")
    assert main(["testbed", "check", tb]) == 1
    assert main(["run", tb, "--system", "bm25", "--out", str(out / "c")]) == 2          # refuses a changed testbed


def test_helpful_errors(tmp_path, capsys):
    assert main(["validate", str(tmp_path / "nope.json")]) == 2
    assert "no such file" in capsys.readouterr().err
    build = tmp_path / "tb"
    main(["testbed", "build", str(build)])
    assert main(["run", str(build), "--system", "llama-server"]) == 2
    assert "--embed-url" in capsys.readouterr().err
