import math

import pytest

from familiar_eval.cases import SearchCase, Turn
from familiar_eval.model import AskTrace, Hit, SearchTrace
from familiar_eval.scorers import score_ask, score_search


def trace(*paths, **kw):
    return SearchTrace("q", [Hit(p, 1.0 - i * 0.1, **kw) for i, p in enumerate(paths)])


def test_rank_metrics_by_hand():
    case = SearchCase("q", ["a", "b"], "t")
    s = score_search(case, trace("x", "a", "y", "b"))
    assert s.ranks == [2, 4]
    assert s.reciprocal_rank == 0.5
    assert s.recall1 == 0 and s.recall5 == 1.0 and s.recall10 == 1.0
    ideal = 1 + 1 / math.log2(3)
    assert s.ndcg10 == pytest.approx((1 / math.log2(3) + 1 / math.log2(5)) / ideal)


def test_recall_divides_by_what_fits_in_k():
    case = SearchCase("q", ["a", "b", "c"], "t")
    s = score_search(case, trace("a", "x", "x2"))
    assert s.recall1 == 1.0                 # one slot, one right answer in it: full marks
    assert s.recall5 == pytest.approx(1 / 3)


def test_nothing_found_scores_zero_but_a_check_only_case_is_not_scored():
    s = score_search(SearchCase("q", ["a"], "t"), trace("x"))
    assert s.reciprocal_rank == 0 and s.ranks == [] and s.scored
    check = score_search(SearchCase("q", [], "t", absent=["trap"]), trace("trap"))
    assert not check.scored and check.absent_shown == ["trap"]      # with nothing expected, anywhere in the list counts


def test_a_trap_only_counts_in_the_top_ten_when_something_is_expected():
    case = SearchCase("q", ["a"], "t", absent=["trap"])
    assert score_search(case, trace("a", "trap")).absent_shown == ["trap"]
    far = trace("a", *[f"f{i}" for i in range(12)], "trap")
    assert score_search(case, far).absent_shown == []


def test_page_and_moment_must_match_not_just_the_file():
    page = SearchCase("q", ["doc.pdf#3"], "t")
    assert score_search(page, SearchTrace("q", [Hit("doc.pdf", 1, "page", 2)])).location is True
    assert score_search(page, SearchTrace("q", [Hit("doc.pdf", 1, "page", 1)])).location is False
    assert score_search(page, SearchTrace("q", [Hit("doc.pdf", 1, "file")])).location is False
    assert score_search(page, SearchTrace("q", [Hit("other.pdf", 1, "page", 2)])).location is False   # not found at all
    moment = SearchCase("q", ["a.m4a@30-60"], "t")
    assert score_search(moment, SearchTrace("q", [Hit("a.m4a", 1, "audio", seconds=35)])).location is True
    assert score_search(moment, SearchTrace("q", [Hit("a.m4a", 1, "audio", seconds=0)])).location is False
    assert score_search(moment, SearchTrace("q", [Hit("a.m4a", 1, "audio", seconds=55)])).location is True   # window half inside
    assert score_search(moment, SearchTrace("q", [Hit("a.m4a", 1, "audio", seconds=58)])).location is False
    assert score_search(moment, SearchTrace("q", [Hit("a.m4a", 1, "frame", seconds=62)])).location is True  # frames: 3 s slack
    assert score_search(moment, SearchTrace("q", [Hit("a.m4a", 1, "frame", seconds=64)])).location is False


def test_margin_is_best_right_minus_best_wrong():
    s = score_search(SearchCase("q", ["a"], "t"), SearchTrace("q", [Hit("x", 0.9), Hit("a", 0.7)]))
    assert s.margin == pytest.approx(-0.2)
    s = score_search(SearchCase("q", ["a"], "t"), SearchTrace("q", [Hit("a", 0.9), Hit("x", 0.7)]))
    assert s.margin == pytest.approx(0.2)


def test_unsupported_and_errors_are_not_misses():
    s = score_search(SearchCase("q", ["a"], "image"), SearchTrace("q", [], unsupported=True))
    assert s.unsupported and not s.scored
    s = score_search(SearchCase("q", ["a"], "t"), SearchTrace("q", [], error="boom"))
    assert s.unsupported and not s.scored


def answer(text, cited=(), **kw):
    return AskTrace("c", 0, "q", text, list(cited), **kw)


def test_every_fact_group_must_match_with_any_alternative():
    turn = Turn("q", facts=[["15000", "15k"], ["refundable"]])
    assert score_ask(turn, answer("It is Rs 15,000 and refundable.")).correct       # commas inside numbers are removed
    assert score_ask(turn, answer("About 15k, refundable [1].")).correct
    assert not score_ask(turn, answer("It is 15k.")).correct                         # second group missing
    assert not score_ask(turn, answer("I couldn't find that, but 15k refundable")).correct   # a refusal is never right


def test_forbidden_claims_and_curly_quotes():
    turn = Turn("q", facts=[["car"]], forbid=["health renews first"])
    assert score_ask(turn, answer("The car one renews first.")).correct
    assert not score_ask(turn, answer("The car is later; health renews first.")).correct
    none = Turn("q", none=True)
    assert score_ask(none, answer("I couldn’t find that in your files.")).correct       # curly quote
    assert not score_ask(none, answer("It is 12 months.")).correct


def test_citing_the_right_file():
    turn = Turn("q", facts=[["x"]], gold=["docs/lease.docx"])
    assert score_ask(turn, answer("x [1]", ["/home/me/docs/lease.docx"])).cited_right is True
    assert score_ask(turn, answer("x [1]", ["docs/lease.docx"])).cited_right is True
    assert score_ask(turn, answer("x", ["docs/other.txt"])).cited_right is False
    assert score_ask(Turn("q", facts=[["x"]]), answer("x")).cited_right is None


def test_a_repeated_answer_is_wrong_even_when_it_contains_the_facts():
    turn = Turn("q", facts=[["15000"]])
    first = "The deposit is 15000. [1]"
    assert not score_ask(turn, answer("The  deposit is 15000. [2]"), previous_answer=first).correct
    assert score_ask(turn, answer("15000 it is."), previous_answer=first).correct


def test_unsupported_ask():
    s = score_ask(Turn("q", facts=[["x"]]), AskTrace("c", 0, "q", "", unsupported=True))
    assert s.unsupported and not s.scored
