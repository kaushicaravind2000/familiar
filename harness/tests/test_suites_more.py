import json

import pytest

from familiar_eval.cases import CaseError
from familiar_eval.cli import main
from familiar_eval.runner import run, score
from familiar_eval.suites import build_beir, init_cases, load_folder_suite, load_suite, verify
from familiar_eval.systems.bm25 import BM25


def make_folder(tmp_path):
    f = tmp_path / "docs"
    f.mkdir()
    (f / "tax.txt").write_text("Income tax return for 2025 is due on 31 July. Keep Form 16 ready.")
    (f / "trip.md").write_text("# Goa trip\nBook the beach hotel near Calangute before December.")
    (f / "node_modules").mkdir()
    (f / "node_modules/x.txt").write_text("ignored")
    return f


def test_your_own_folder_needs_real_questions_before_it_runs(tmp_path):
    f = make_folder(tmp_path)
    cases = tmp_path / "c.json"
    assert init_cases(f, cases) == 2
    with pytest.raises(CaseError, match="still start with 'TODO'"):
        load_folder_suite(f, cases)
    with pytest.raises(CaseError, match="already exists"):
        init_cases(f, cases)
    data = json.loads(cases.read_text())
    data["queries"][0]["q"] = "when is my tax return due"
    data["queries"][1]["q"] = "beach hotel booking"
    cases.write_text(json.dumps(data))
    suite = load_folder_suite(f, cases)
    scored = score(run(BM25(), suite, "mine"), suite)
    assert [s.reciprocal_rank for s in scored.search] == [1.0, 1.0]
    data["queries"][0]["expect"] = ["missing.txt"]
    cases.write_text(json.dumps(data))
    with pytest.raises(CaseError, match="aren't in the folder"):
        load_folder_suite(f, cases)


def test_cli_runs_on_your_own_folder(tmp_path, capsys):
    f = make_folder(tmp_path)
    cases = tmp_path / "c.json"
    assert main(["init", str(f), "--cases", str(cases)]) == 0
    assert main(["run", "--corpus", str(f), "--cases", str(cases), "--out", str(tmp_path / "o")]) == 2
    assert "TODO" in capsys.readouterr().err
    assert main(["run", "--corpus", str(f)]) == 2
    assert "--cases" in capsys.readouterr().err


def beir_source(tmp_path):
    src = tmp_path / "scifact"
    (src / "qrels").mkdir(parents=True)
    docs = [{"_id": f"d{i}", "title": f"T{i}", "text": f"document number {i} about topic{i % 5}"} for i in range(60)]
    (src / "corpus.jsonl").write_text("\n".join(json.dumps(d) for d in docs))
    qs = [{"_id": f"q{i}", "text": f"topic{i % 5} document {i}"} for i in range(10)]
    (src / "queries.jsonl").write_text("\n".join(json.dumps(q) for q in qs))
    rows = ["query-id\tcorpus-id\tscore"] + [f"q{i}\td{i}\t1" for i in range(10)] + ["q0\td50\t0", "q99\td1\t1"]
    (src / "qrels/test.tsv").write_text("\n".join(rows))
    return src


def test_a_beir_dataset_becomes_a_normal_testbed(tmp_path):
    src = beir_source(tmp_path)
    suite = build_beir(src, tmp_path / "tb", max_docs=30, max_queries=6, seed=3)
    assert len(suite.search) == 6 and len(suite.manifest) == 30           # all relevant docs kept, the rest sampled
    for c in suite.search:
        assert all((suite.corpus / e).exists() for e in c.expect)
    assert verify(tmp_path / "tb") == [] and load_suite(tmp_path / "tb").name == "beir:scifact"
    again = build_beir(src, tmp_path / "tb2", max_docs=30, max_queries=6, seed=3)
    assert again.digest == suite.digest                                   # seeded: reproducible
    scored = score(run(BM25(), suite, "b"), suite)
    assert sum(s.reciprocal_rank for s in scored.search) / 6 > 0.5


def test_beir_errors_are_clear(tmp_path):
    with pytest.raises(CaseError, match="found"):
        build_beir(tmp_path / "nope", tmp_path / "o")
    (tmp_path / "keep").mkdir()
    (tmp_path / "keep/mine.txt").write_text("x")
    with pytest.raises(FileExistsError):
        build_beir(beir_source(tmp_path), tmp_path / "keep")
