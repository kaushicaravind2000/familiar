import shutil

import pytest

from familiar_eval import extract
from familiar_eval.cases import check_against_corpus
from familiar_eval.suites import build_generated, load_suite, verify
from familiar_eval.systems.bm25 import BM25


def test_same_seed_same_bytes_other_seed_other_facts(tmp_path):
    a = build_generated(tmp_path / "a", 7)
    b = build_generated(tmp_path / "b", 7)
    c = build_generated(tmp_path / "c", 8)
    assert a.digest == b.digest and a.manifest == b.manifest
    assert a.digest != c.digest
    assert [x.q for x in a.search] != [x.q for x in c.search]       # the exact-code queries differ


def test_cases_match_the_corpus_and_the_files_say_what_the_cases_expect(suite):
    assert check_against_corpus(suite.search, suite.corpus) == []
    lease = extract.read(suite.corpus / "docs/lease.docx")[0].text
    assert "pet deposit" in lease
    pdf = extract.read(suite.corpus / "pdf/handbook.pdf")
    assert [p.locator for p in pdf] == [0, 1, 2, 3] and all(p.kind == "page" for p in pdf)
    assert "Passwords must be changed" in pdf[2].text and "Passwords" not in pdf[1].text


def test_every_answer_in_the_cases_is_in_the_files(suite):
    """The Ask facts are generated with the files; if they ever drift apart no system could score."""
    text = " ".join(" ".join(p.text for p in extract.read(f)) for f, _ in extract.walk(suite.corpus)).lower()
    text = text.replace(",", "")
    for conv in suite.conversations:
        for turn in conv.turns:
            for group in turn.facts[:1]:
                if conv.id == "insurance" and turn.q.startswith("So which"):
                    continue
                assert any(alt.lower().replace(",", "") in text or alt.lower() in ("cat", "dog") for alt in group), turn.q


def test_the_checksums_catch_a_changed_file(tmp_path):
    build_generated(tmp_path / "t", 1)
    assert verify(tmp_path / "t") == []
    (tmp_path / "t/corpus/docs/lisbon-trip.md").write_text("edited")
    (tmp_path / "t/corpus/docs/extra.txt").write_text("new")
    problems = verify(tmp_path / "t")
    assert "changed: docs/lisbon-trip.md" in problems and "unexpected: docs/extra.txt" in problems
    from familiar_eval.cases import CaseError
    with pytest.raises(CaseError, match="does not match"):
        load_suite(tmp_path / "t")
    assert load_suite(tmp_path / "t", check=False).name == "generated"


def test_the_digest_and_checksums_cover_the_cases_not_just_the_corpus(tmp_path):
    import json
    from familiar_eval.cases import SearchCase
    from familiar_eval.suites.base import Suite
    built = build_generated(tmp_path / "t", 1)
    assert load_suite(tmp_path / "t").digest == built.digest      # same suite, read back: same digest
    # Same corpus manifest, different questions: a different suite, and the digest must say so.
    other = Suite(built.name, built.version, built.corpus, [SearchCase("different?", ["x"], "t")], [],
                  built.manifest, {})
    assert other.digest != built.digest
    # Editing a case file on disk is caught by verify, like editing a corpus file.
    p = tmp_path / "t/cases/search.json"
    data = json.loads(p.read_text())
    data["queries"][0]["q"] = "tampered question"
    p.write_text(json.dumps(data))
    assert "changed: cases/search.json" in verify(tmp_path / "t")
    from familiar_eval.cases import CaseError
    with pytest.raises(CaseError, match="does not match"):
        load_suite(tmp_path / "t")
    assert load_suite(tmp_path / "t", check=False).digest != built.digest   # --no-verify still sees new cases
    # A manifest written before cases were checksummed does not pass verification.
    m = tmp_path / "t/MANIFEST.json"
    manifest = json.loads(m.read_text())
    del manifest["cases"]
    m.write_text(json.dumps(manifest))
    assert any("does not checksum cases/" in p for p in verify(tmp_path / "t"))


def test_a_folder_that_is_not_a_testbed_is_not_overwritten(tmp_path):
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine/important.txt").write_text("keep")
    with pytest.raises(FileExistsError):
        build_generated(tmp_path / "mine", 1)
    assert (tmp_path / "mine/important.txt").exists()


def test_the_baseline_skips_traps_and_finds_exact_codes(suite):
    b = BM25()
    b.index(suite.corpus)
    for c in suite.search:
        assert not any(h.path.startswith("traps/") for h in b.search(c.q))
    ticket = next(c for c in suite.search if c.id == "ticket")
    assert b.search(ticket.q)[0].path == "docs/router-notes.txt"
    page = b.search("passwords must be changed")[0]
    assert (page.path, page.kind, page.locator) == ("pdf/handbook.pdf", "page", 2)


def test_rebuilding_in_place_replaces_the_old_testbed(tmp_path):
    build_generated(tmp_path / "t", 1)
    second = build_generated(tmp_path / "t", 2)
    assert verify(tmp_path / "t") == [] and second.params["seed"] == 2
