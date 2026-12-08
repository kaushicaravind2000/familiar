"""Familiar itself, driven through its `fam` command-line tool, so the app's real search is scored by the same
rubric as any other system.

    swift build -c release              # in the Familiar repo; the binary is .build/release/fam
    familiar-eval run testbed --system familiar --fam .build/release/fam

It uses a private index (FAMILIAR_INDEX points at a temporary file), never your own. `fam search` loads the model on
every call, so a run takes a while; it prints at most 15 results, which is all the harness needs (it scores the top 10).
Ask is not driven from here yet: `fam converse-eval` scores it, and `familiar-eval import-fam` reads that report."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path

from ..model import Hit
from .base import BaseSystem

VIDEO = {".mp4", ".mov", ".m4v"}
_RANK = re.compile(r"^\s*\d+\.\s+(-?\d+(?:\.\d+)?)\s+(.*)$")
_PLACE = re.compile(r"\s\((Page \d+|Slide \d+|at \d+(?::\d\d){1,2})\)(?:\s✱)?$")


def parse_search(output: str, corpus: Path | None = None) -> list[Hit]:
    """Turn `fam search` output into hits. Lines: ` 1. 0.612  name (Page 3) ✱`, then the path, then a snippet."""
    lines = output.splitlines()
    hits: list[Hit] = []
    i = 0
    real = os.path.realpath(corpus) if corpus else None
    while i < len(lines):
        m = _RANK.match(lines[i])
        if not m or i + 1 >= len(lines):
            i += 1
            continue
        score, head = float(m.group(1)), m.group(2)
        path = lines[i + 1].strip()
        i += 2
        if real:
            rp = os.path.realpath(path)
            if rp.startswith(real + os.sep):
                path = os.path.relpath(rp, real)
        kind, locator, seconds = "file", None, None
        p = _PLACE.search(" " + head)
        if p:
            word, rest = p.group(1).split(" ", 1)
            if word in ("Page", "Slide"):
                kind, locator = "page", int(rest) - 1
            else:
                parts = [int(x) for x in rest.split(":")]
                seconds = float(sum(v * 60 ** k for k, v in enumerate(reversed(parts))))
                kind = "frame" if Path(path).suffix.lower() in VIDEO else "audio"
        hits.append(Hit(path, score, kind, locator, seconds))
    return hits


class FamiliarCLI(BaseSystem):
    name = "familiar"
    capabilities = {"search"}
    modalities = {"text", "pdf", "office", "image", "audio", "video"}

    def __init__(self, fam: str = "fam", timeout: float = 600):
        self.fam, self.timeout = fam, timeout
        self._tmp = tempfile.TemporaryDirectory(prefix="familiar-eval-")
        self.env = {**os.environ, "FAMILIAR_INDEX": str(Path(self._tmp.name) / "index.sqlite")}
        self.corpus: Path | None = None

    def describe(self) -> dict:
        try:
            version = subprocess.run([self.fam, "status"], capture_output=True, text=True, env=self.env,
                                     timeout=60).stdout.strip().splitlines()[:1]
        except (OSError, subprocess.SubprocessError):
            version = []
        return {"name": self.name, "fam": self.fam, "status": version[0] if version else None}

    def _fam(self, *args: str) -> str:
        try:
            r = subprocess.run([self.fam, *args], capture_output=True, text=True, env=self.env, timeout=self.timeout)
        except FileNotFoundError:
            raise RuntimeError(f"can't run {self.fam!r}. Build it with `swift build -c release` and pass --fam "
                               ".build/release/fam") from None
        if r.returncode != 0:
            raise RuntimeError(f"fam {args[0]} failed: {(r.stderr or r.stdout).strip()[:300]}")
        return r.stdout

    def index(self, corpus: Path) -> None:
        self.corpus = Path(corpus)
        self._fam("index", str(corpus))

    def search(self, query: str) -> list[Hit]:
        return parse_search(self._fam("search", query), self.corpus)

    def close(self) -> None:
        self._tmp.cleanup()
