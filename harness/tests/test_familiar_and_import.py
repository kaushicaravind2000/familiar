import json
import math
import os
import stat
import textwrap

import pytest

from familiar_eval import importers, report as rpt
from familiar_eval.cases import CaseError, SearchCase
from familiar_eval.cli import main
from familiar_eval.model import Hit, SearchTrace
from familiar_eval.scorers import score_search
from familiar_eval.systems.familiar_cli import FamiliarCLI, parse_search

OUTPUT = """\
 1. 0.712  Handbook.pdf (Page 3) ✱
      /data/corpus/pdf/handbook.pdf
      Passwords must be changed every 90 days.
 2. 0.601  lease.docx
      /data/corpus/docs/lease.docx
 3. 0.455  deck.pptx (Slide 2)
      /data/corpus/office/deck.pptx
 4. 0.401  podcast.m4a (at 1:05)
      /data/corpus/audio/podcast.m4a
 5. 0.380  zoo.mov (at 1:02:03)
      /data/corpus/video/zoo.mov
 6. 0.100  elsewhere.txt
      /somewhere/else/elsewhere.txt
6 results in 0.12 s
"""


def test_fam_search_output_becomes_hits(tmp_path):
    hits = parse_search(OUTPUT)
    assert [h.path for h in hits][:2] == ["/data/corpus/pdf/handbook.pdf", "/data/corpus/docs/lease.docx"]
    assert (hits[0].kind, hits[0].locator, hits[0].score) == ("page", 2, 0.712)       # "Page 3" is page index 2
    assert (hits[1].kind, hits[1].locator) == ("file", None)
    assert (hits[2].kind, hits[2].locator) == ("page", 1)                              # a slide
    assert (hits[3].kind, hits[3].seconds) == ("audio", 65.0)
    assert (hits[4].kind, hits[4].seconds) == ("frame", 3723.0)                        # video: a frame, 1:02:03
    rel = parse_search(OUTPUT, tmp_path)
    assert rel[0].path.startswith("/data/")                                            # outside the corpus: unchanged
    corpus = tmp_path / "c"
    (corpus / "docs").mkdir(parents=True)
    (corpus / "docs/lease.docx").write_text("x")
    out = parse_search(OUTPUT.replace("/data/corpus", str(corpus)), corpus)
    assert out[1].path == "docs/lease.docx"


def test_the_fam_adapter_runs_a_fake_fam(tmp_path, suite):
    fake = tmp_path / "fam"
    fake.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env python3
        import os, sys
        assert os.environ["FAMILIAR_INDEX"].endswith("index.sqlite")      # a private index, never the user's
        if sys.argv[1] == "index":
            sys.exit(0)
        if sys.argv[1] == "search":
            print(" 1. 0.900  lease.docx")
            print("      {suite.corpus}/docs/lease.docx")
            sys.exit(0)
        if sys.argv[1] == "status":
            print("1 files"); sys.exit(0)
        sys.exit(3)
        """))
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    s = FamiliarCLI(str(fake))
    s.index(suite.corpus)
    assert s.search("anything")[0].path == "docs/lease.docx"
    assert s.describe()["status"] == "1 files"
    s.close()
    with pytest.raises(RuntimeError, match="swift build"):
        FamiliarCLI(str(tmp_path / "nope")).index(suite.corpus)


def swift_outcome(**kw):
    base = {"q": "q", "tag": "t", "ranks": [], "expectedFiles": 1, "recall1": 0, "recall5": 0, "recall10": 0,
            "reciprocalRank": 0, "ndcg10": 0, "location": None, "absentShown": [], "milliseconds": 5.0, "margin": 0.0,
            "top": []}
    return {**base, **kw}


def test_python_scorer_matches_the_swift_formulas(tmp_path):
    """Numbers computed by hand from Eval.swift's formulas for one ranking, compared with the Python scorer."""
    ideal = 1 + 1 / math.log2(3)
    swift = swift_outcome(q="q", expectedFiles=2, ranks=[2, 4], recall1=0.0, recall5=1.0, recall10=1.0,
                          reciprocalRank=0.5, ndcg10=(1 / math.log2(3) + 1 / math.log2(5)) / ideal, margin=-0.1,
                          top=["x", "a", "y"])
    p = tmp_path / "fam.json"
    p.write_text(json.dumps({"label": "swift", "date": "d", "profile": "standard", "outcomes": [swift]}))
    imported = importers.import_fam(p).search[0]
    mine = score_search(SearchCase("q", ["a", "b"], "t"), SearchTrace("q", [Hit("x", 0.8), Hit("a", 0.7), Hit("y", 0.5), Hit("b", 0.4)]))
    for field in ("ranks", "expected_files", "recall1", "recall5", "recall10", "reciprocal_rank", "ndcg10", "top"):
        assert getattr(imported, field) == pytest.approx(getattr(mine, field)), field
    assert imported.margin == pytest.approx(mine.margin)       # best right 0.7 minus best wrong 0.8


def test_a_fam_report_and_a_python_report_can_be_compared(tmp_path, capsys):
    outcomes = [swift_outcome(q=f"q{i}", ranks=[1], recall1=1, recall5=1, recall10=1, reciprocalRank=1, ndcg10=1)
                for i in range(12)]
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps({"label": "app", "outcomes": outcomes}))
    worse = [swift_outcome(q=f"q{i}", ranks=[3], recall5=1, recall10=1, reciprocalRank=1 / 3, ndcg10=0.5) for i in range(12)]
    b.write_text(json.dumps({"label": "other", "outcomes": worse}))
    assert main(["import-fam", str(a), "--out", str(tmp_path / "a.h.json")]) == 0
    assert main(["import-fam", str(b), "--out", str(tmp_path / "b.h.json")]) == 0
    assert main(["gate", str(tmp_path / "a.h.json"), str(tmp_path / "b.h.json")]) == 1      # clearly worse
    assert main(["gate", str(tmp_path / "a.h.json"), str(tmp_path / "a.h.json")]) == 0
    assert "GATE FAILED" in capsys.readouterr().out


def test_converse_reports_import(tmp_path):
    turns = [{"conversation": "pet", "index": 0, "question": "q", "standalone": "q", "searches": [], "carried": 0,
              "answer": "cat", "correct": True, "citedRight": True, "unsupported": False, "seconds": 1.2},
             {"conversation": "pet", "index": 1, "question": "q2", "standalone": "q2", "searches": [], "carried": 0,
              "answer": "no", "correct": False, "citedRight": None, "unsupported": False, "seconds": 1.0}]
    p = tmp_path / "c.json"
    p.write_text(json.dumps(turns))
    s = importers.import_fam(p)
    assert [a.correct for a in s.ask] == [True, False] and s.ask[0].cited_right is True
    assert "follow-ups 0/1" in rpt.summary(s)
    with pytest.raises(CaseError, match="not a"):
        importers.import_fam_eval(p)
