"""A lexical baseline with no model and no download: BM25 over the words in each file (each page of a PDF).

It is here for three reasons: the whole harness runs in seconds with nothing installed, which makes it the CI smoke
test; it is a baseline any embedding model should beat on paraphrased queries; and it shows what exact-word cases
(`exact` tag) need from an embedding model."""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

from .. import extract
from ..model import Hit
from .base import BaseSystem

_WORD = re.compile(r"[\w']+", re.UNICODE)
STOP = {"the", "a", "an", "of", "to", "and", "or", "in", "is", "it", "my", "for", "on", "at", "by", "with", "what",
        "when", "how", "do", "does", "i", "me", "are", "was", "be", "that", "this", "can", "from", "about"}


def tokens(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in STOP]


class BM25(BaseSystem):
    name = "bm25"
    capabilities = {"search"}
    modalities = {"text", "pdf", "office"}

    def __init__(self, k1: float = 1.5, b: float = 0.75, limit: int = 20):
        self.k1, self.b, self.limit = k1, b, limit
        self.docs: list[tuple[str, str, int | None, Counter, int]] = []   # path, kind, locator, counts, length
        self.df: Counter = Counter()
        self.avg = 1.0

    def describe(self) -> dict:
        return {"name": self.name, "k1": self.k1, "b": self.b, "model": None}

    def index(self, corpus: Path) -> None:
        self.docs, self.df = [], Counter()
        for path, rel in extract.walk(corpus):
            title = tokens(Path(rel).stem.replace("-", " ").replace("_", " "))
            for piece in extract.read(path):
                toks = title + tokens(piece.text)
                if not toks:
                    continue
                counts = Counter(toks)
                self.docs.append((rel, piece.kind, piece.locator, counts, len(toks)))
                self.df.update(counts.keys())
        self.avg = sum(d[4] for d in self.docs) / max(len(self.docs), 1)

    def search(self, query: str) -> list[Hit]:
        q = tokens(query)
        n = len(self.docs)
        best: dict[str, Hit] = {}
        for path, kind, loc, counts, length in self.docs:
            s = 0.0
            for t in q:
                f = counts.get(t, 0)
                if not f:
                    continue
                idf = math.log(1 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
                s += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * length / self.avg))
            if s > 0 and (path not in best or s > best[path].score):
                best[path] = Hit(path, s, kind, loc)
        return sorted(best.values(), key=lambda h: -h.score)[: self.limit]
