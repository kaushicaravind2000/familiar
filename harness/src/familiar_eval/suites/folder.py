"""Your own files as a suite. You write the questions (and what a right answer is); the harness does the rest and
nothing leaves your machine. This is the only test that matches your real use, and it is small and hand-labelled, so
keep its results apart from the generated suite's."""

from __future__ import annotations

import json
from pathlib import Path

from .. import extract
from ..cases import CaseError, SearchCase, dump_search, load_conversations, load_search
from .base import Suite, manifest_of

PLACEHOLDER = "TODO"


def init_cases(folder: str | Path, out: str | Path, count: int = 10) -> int:
    """Write a starter cases file naming real files in the folder, with questions for you to fill in."""
    folder, out = Path(folder), Path(out)
    if out.exists():
        raise CaseError(f"{out} already exists; not overwriting it")
    files = [rel for _, rel in extract.walk(folder)][:count]
    if not files:
        raise CaseError(f"{folder}: no files a system can read (text, Markdown, HTML, Word, PDF)")
    cases = [SearchCase(f"{PLACEHOLDER}: how you would describe {rel} to find it", [rel], "mine", id=f"mine-{i}")
             for i, rel in enumerate(files, 1)]
    out.write_text(json.dumps(dump_search(cases), indent=1))
    return len(files)


def load_folder_suite(folder: str | Path, cases: str | Path, conversations: str | Path | None = None) -> Suite:
    folder = Path(folder)
    if not folder.is_dir():
        raise CaseError(f"{folder}: not a folder")
    loaded = load_search(cases)
    todo = [c.key for c in loaded.cases if c.q.startswith(PLACEHOLDER)]
    if todo:
        raise CaseError(f"{len(todo)} questions in {cases} still start with '{PLACEHOLDER}' ({', '.join(todo[:3])}…): "
                        "replace them with what you would really type, then run again")
    from ..cases import check_against_corpus
    problems = check_against_corpus(loaded.cases, folder)
    if problems:
        raise CaseError("cases name files that aren't in the folder:\n  " + "\n  ".join(problems[:8]))
    convs = load_conversations(conversations) if conversations else []
    return Suite("mine", "user", folder, loaded.cases, convs, manifest_of(folder), {"folder": folder.name})
