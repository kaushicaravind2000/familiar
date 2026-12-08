"""Reading text out of files, for systems that index a folder themselves (BM25, the llama-server adapter).

Each reader returns pieces: (text, kind, locator). A page of a PDF is one piece with its 0-based page number, so a
search can be scored on landing on the right page, not just the right file."""

from __future__ import annotations

import re
import zipfile
from html import unescape
from pathlib import Path

TEXT = {".txt", ".md", ".rst", ".org", ".tex", ".csv", ".log", ".json"}
SKIP_DIRS = {"node_modules", ".git", ".venv", "build", "__pycache__"}


class Piece(tuple):
    __slots__ = ()

    def __new__(cls, text: str, kind: str = "text", locator: int | None = None):
        return tuple.__new__(cls, (text, kind, locator))

    text = property(lambda s: s[0])
    kind = property(lambda s: s[1])
    locator = property(lambda s: s[2])


def _strip_tags(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    return unescape(re.sub(r"<[^>]+>", " ", html))


def _docx(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    return unescape(re.sub(r"<[^>]+>", " ", re.sub(r"</w:p>", "\n", xml)))


def _pdf(path: Path) -> list[Piece]:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise RuntimeError("reading PDFs needs pypdf: pip install pypdf") from None
    return [Piece(page.extract_text() or "", "page", i) for i, page in enumerate(PdfReader(str(path)).pages)]


def read(path: Path) -> list[Piece]:
    ext = path.suffix.lower()
    if ext in TEXT:
        return [Piece(path.read_text(errors="replace"))]
    if ext in (".html", ".htm"):
        return [Piece(_strip_tags(path.read_text(errors="replace")))]
    if ext == ".docx":
        return [Piece(_docx(path))]
    if ext == ".pdf":
        return _pdf(path)
    return []


def walk(corpus: Path, hidden: bool = False):
    """Files a system should read: skips hidden folders and dependency or build folders, as Familiar does."""
    for p in sorted(corpus.rglob("*")):
        rel = p.relative_to(corpus)
        if not p.is_file() or p.name == "MANIFEST.json":     # the testbed's own checksum list is not a document
            continue
        if not hidden and any(part.startswith(".") for part in rel.parts):
            continue
        if any(part in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        yield p, rel.as_posix()
