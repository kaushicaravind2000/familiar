"""A suite is a corpus plus the cases that test a system on it. Generated, Hugging Face and 'mine' suites all return one."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from ..cases import Conversation, SearchCase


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
        """One hash for the whole corpus: equal digests mean equal files."""
        blob = json.dumps(self.manifest, sort_keys=True).encode()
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


def verify(root: Path) -> list[str]:
    """Problems with a built testbed: files changed, missing or added since it was written."""
    saved = root / "MANIFEST.json"
    if not saved.exists():
        return [f"{root} has no MANIFEST.json: not a built testbed (familiar-eval testbed build {root})"]
    want = json.loads(saved.read_text())["files"]
    have = manifest_of(root / "corpus")
    problems = [f"changed: {p}" for p in want if p in have and have[p] != want[p]]
    problems += [f"missing: {p}" for p in want if p not in have]
    problems += [f"unexpected: {p}" for p in have if p not in want]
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
