from familiar_eval import html as h, report as rpt
from familiar_eval.runner import run, score
from familiar_eval.model import Hit
from test_pipeline import Oracle


def test_the_page_is_self_contained_and_escapes_everything(suite):
    scored = score(run(Oracle(suite, wrong_for={"tea"}), suite, "<img src=x onerror=alert(1)>"), suite)
    scored.search[0].top = ["<script>alert(1)</script>"]
    page = h.render(scored)
    assert "<script" not in page and "<img src=x" not in page and "http://" not in page and "https://" not in page
    assert "&lt;img src=x onerror=alert(1)&gt;" in page
    assert "<title>" in page and "tea" in page            # the miss is listed


def test_comparison_page_shows_verdict_notes_and_moved_cases(suite):
    good = score(run(Oracle(suite), suite, "good"), suite)
    bad = score(run(Oracle(suite, wrong_for={"tea", "coffee", "salary", "vitamin", "lisbon", "db-owner", "ticket"}),
                    suite, "bad"), suite)
    page = h.render(bad, (good, rpt.compare(good, bad)))
    assert "WORSE" in page and "First right answer moved" in page and "fewer than 8 independent cases" in page
    assert "Ask:" in page


def test_unsupported_is_stated_not_hidden(suite):
    from test_pipeline import Blind
    page = h.render(score(run(Blind(), suite), suite))
    assert "Not supported by this system" in page and "Ask is not supported" in page
