"""A suite is a corpus plus the cases that test a system on it. Generated, Hugging Face and 'mine' suites all return one."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from ..cases import Conversation, SearchCase, dump_conversations, dump_search


@dataclass
class Suite:
    name: str
    version: str
    corpus: Path
    search: list[SearchCase]
    conversations: list[Conversation] = field(default_factory=list)
    manifest: dict[str, str] = field(default_factory=dict)      # relative path → sha256
    params: dict = field(default_factory=dict)                  # seed etc.

    @property
    def digest(self) -> str:
        """One hash for the whole suite: equal digests mean equal corpus files and equal cases. The cases are
        part of it because the questions and expected answers are half of what a score means; a digest over the
        corpus alone called two suites the same after every question had been changed."""
        blob = json.dumps({"files": self.manifest, "search": dump_search(self.search),
                           "conversations": dump_conversations(self.conversations)},
                          sort_keys=True).encode()
        return hashlib.sha256(blob).hexdigest()[:16]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest_of(corpus: Path) -> dict[str, str]:
    return {p.relative_to(corpus).as_posix(): sha256(p) for p in sorted(corpus.rglob("*")) if p.is_file()
            and p.name != "MANIFEST.json"}


def cases_manifest(root: Path) -> dict[str, str]:
    """Checksums of a built testbed's case files, as recorded in its MANIFEST.json."""
    cases = root / "cases"
    return {p.name: sha256(p) for p in sorted(cases.glob("*.json"))} if cases.is_dir() else {}


def write_manifest(root: Path, suite: str, version: str, seed: int, files: dict[str, str]) -> None:
    """MANIFEST.json for a built testbed: corpus checksums and case-file checksums, so `verify` covers both."""
    (root / "MANIFEST.json").write_text(json.dumps(
        {"suite": suite, "version": version, "seed": seed, "files": files, "cases": cases_manifest(root)},
        indent=1, sort_keys=True))


def verify(root: Path) -> list[str]:
    """Problems with a built testbed: corpus or case files changed, missing or added since it was written."""
    saved = root / "MANIFEST.json"
    if not saved.exists():
        return [f"{root} has no MANIFEST.json: not a built testbed (familiar-eval testbed build {root})"]
    data = json.loads(saved.read_text())
    want = data["files"]
    have = manifest_of(root / "corpus")
    problems = [f"changed: {p}" for p in want if p in have and have[p] != want[p]]
    problems += [f"missing: {p}" for p in want if p not in have]
    problems += [f"unexpected: {p}" for p in have if p not in want]
    if "cases" not in data:
        # Built before case files were checksummed: nothing here can vouch for the questions, so say so
        # rather than pass. Rebuilding (or `quick`, which rebuilds on any problem) writes the new form.
        problems.append("MANIFEST.json does not checksum cases/, so the questions are unverified: rebuild the testbed")
        return problems
    want_cases, have_cases = data["cases"], cases_manifest(root)
    problems += [f"changed: cases/{p}" for p in want_cases if p in have_cases and have_cases[p] != want_cases[p]]
    problems += [f"missing: cases/{p}" for p in want_cases if p not in have_cases]
    problems += [f"unexpected: cases/{p}" for p in have_cases if p not in want_cases]
    return problems


def load_suite(root: str | Path, check: bool = True) -> Suite:
    """A built testbed folder (corpus/, cases/, MANIFEST.json) as a suite. Refuses a corpus that has been altered."""
    from ..cases import CaseError, load_conversations, load_search

    root = Path(root)
    problems = verify(root)
    if problems and check:
        shown = "\n  ".join(problems[:6])
        raise CaseError(f"{root} does not match its MANIFEST.json, so scores would not be comparable:\n  {shown}\n"
                        "Rebuild it with `familiar-eval testbed build`, or pass --no-verify to run anyway.")
    saved = json.loads((root / "MANIFEST.json").read_text()) if (root / "MANIFEST.json").exists() else {}
    conv = root / "cases/conversations.json"
    return Suite(saved.get("suite", root.name), saved.get("version", "?"), root / "corpus",
                 load_search(root / "cases/search.json").cases, load_conversations(conv) if conv.exists() else [],
                 saved.get("files", {}), {"seed": saved.get("seed")})
