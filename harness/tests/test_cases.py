import json
from pathlib import Path

import pytest

from familiar_eval.cases import (CaseError, Place, SearchCase, check_against_corpus, load_conversations, load_search)

REPO = Path(__file__).resolve().parents[2]


def test_familiar_own_case_files_validate_unchanged():
    cases = load_search(REPO / "evals/core.json")
    assert len(cases.cases) == 114
    assert len(load_conversations(REPO / "evals/conversations.json")) == 15


def test_expectations_name_pages_and_moments():
    c = SearchCase("q", ["a.pdf#5", "b.m4a@30-60", "c.txt", "d.m4a@seg2"], "t")
    w = c.wanted({"d.m4a": [[0, 10], [10.5, 20]]})
    assert w["a.pdf"] == Place(page=4)                        # files count pages from 1, the harness from 0
    assert w["b.m4a"] == Place(start=30, end=60)
    assert w["c.txt"] is None
    assert w["d.m4a"] == Place(start=10.5, end=20)
    with pytest.raises(CaseError, match="no part 3"):
        SearchCase("q", ["d.m4a@seg3"], "t").wanted({"d.m4a": [[0, 1]]})


def test_bad_files_say_where_and_what(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"queries": [{"q": "x", "expect": "a.txt", "tag": "t"}, {"q": "y", "tag": "t"}]}))
    with pytest.raises(CaseError) as e:
        load_search(p)
    assert "queries/0/expect" in str(e.value) and "queries/1" in str(e.value)
    p.write_text("{nope")
    with pytest.raises(CaseError, match="not JSON"):
        load_search(p)
    with pytest.raises(CaseError, match="no such file"):
        load_search(tmp_path / "missing.json")


def test_duplicate_cases_are_refused(tmp_path):
    p = tmp_path / "c.json"
    q = {"q": "same", "expect": ["a"], "tag": "t"}
    p.write_text(json.dumps({"queries": [q, q]}))
    with pytest.raises(CaseError, match="unique"):
        load_search(p)


def test_missing_files_are_found_before_the_run(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    cases = [SearchCase("q", ["a.txt", "gone.pdf#3"], "t", absent=["trap/never.txt"])]
    problems = check_against_corpus(cases, tmp_path)
    assert any("gone.pdf" in p for p in problems) and any("trap/never.txt" in p for p in problems)
    assert not any("a.txt" in p and "expected" in p for p in problems)
