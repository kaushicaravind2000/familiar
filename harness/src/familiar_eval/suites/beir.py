"""A public retrieval benchmark in BEIR format, as a suite. BEIR is the common layout for retrieval sets (SciFact,
NFCorpus, FiQA, and many more): `corpus.jsonl`, `queries.jsonl`, `qrels/test.tsv`.

The harness does not download anything. Fetch a dataset yourself (check its licence), then point this at the folder:

    familiar-eval from-beir ~/data/scifact testbed-scifact --max-docs 2000 --max-queries 100

Each document becomes `<id>.txt` in the new testbed, so any system that indexes a folder can be scored. The result is a
normal testbed (corpus, cases, checksums). Public benchmarks are probably in some models' training data: treat their
scores as 'public', beside the generated and personal suites, never instead of them."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import random
import re
from pathlib import Path

from ..cases import CaseError, SearchCase, dump_search
from .base import Suite, manifest_of

VERSION = "beir-1"


def _open(path: Path):
    return gzip.open(path, "rt", encoding="utf-8") if path.suffix == ".gz" else open(path, encoding="utf-8")


def _find(src: Path, names: list[str], what: str) -> Path:
    """A file by any of its usual names, anywhere under the folder (a fetched dataset keeps its own layout)."""
    found = sorted({p for n in names for p in src.rglob(n) if p.is_file()})
    if not found:
        raise CaseError(f"{src}: no {what} found (looked for {', '.join(names)}). A BEIR dataset has corpus.jsonl, "
                        "queries.jsonl and qrels/test.tsv; `familiar-eval fetch` puts each repo in its own folder.")
    if len(found) > 1:
        raise CaseError(f"{src}: more than one {what}: {', '.join(str(p.relative_to(src)) for p in found[:4])}. "
                        "Point at the folder of one dataset.")
    return found[0]


def _jsonl(path: Path):
    try:
        with _open(path) as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)
    except FileNotFoundError:
        raise CaseError(f"{path}: not found. A BEIR folder has corpus.jsonl, queries.jsonl and qrels/test.tsv") from None


def _safe(doc_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", str(doc_id))


def build_beir(src: str | Path, out: str | Path, max_docs: int = 2000, max_queries: int = 100, seed: int = 1,
               split: str = "test") -> Suite:
    src, out = Path(src), Path(out)
    qrels: dict[str, set[str]] = {}
    path = _find(src, [f"{split}.tsv", f"{split}.tsv.gz"], f"{split} qrels")
    try:
        with _open(path) as f:
            for row in csv.reader(f, delimiter="\t"):
                if len(row) >= 3 and row[2].strip().lstrip("-").isdigit() and int(row[2]) > 0:
                    qrels.setdefault(row[0], set()).add(row[1])
    except FileNotFoundError:
        raise CaseError(f"{path}: not found") from None
    queries = {q["_id"]: q["text"] for q in _jsonl(_find(src, ["queries.jsonl", "queries.jsonl.gz"], "queries file"))
               if q["_id"] in qrels}
    rng = random.Random(seed)
    chosen = sorted(queries)
    rng.shuffle(chosen)
    chosen = sorted(chosen[:max_queries])
    relevant = {d for q in chosen for d in qrels[q]}
    docs = {}
    others = []
    for d in _jsonl(_find(src, ["corpus.jsonl", "corpus.jsonl.gz"], "corpus file")):
        if d["_id"] in relevant:
            docs[d["_id"]] = d
        else:
            others.append(d)
    missing = relevant - set(docs)
    if missing:                                           # qrels naming documents the corpus lacks: drop those pairs
        for q in chosen:
            qrels[q] -= missing
        chosen = [q for q in chosen if qrels[q]]
    rng.shuffle(others)
    for d in others[: max(0, max_docs - len(docs))]:
        docs[d["_id"]] = d
    if out.exists() and any(out.iterdir()) and not (out / "MANIFEST.json").exists():
        raise FileExistsError(f"{out} exists and isn't a built testbed; pick an empty folder")
    for p in sorted(out.rglob("*"), reverse=True) if out.exists() else []:
        p.unlink() if p.is_file() else p.rmdir()
    (out / "corpus").mkdir(parents=True, exist_ok=True)
    (out / "cases").mkdir(exist_ok=True)
    for doc_id, d in docs.items():
        title = (d.get("title") or "").strip()
        (out / "corpus" / f"{_safe(doc_id)}.txt").write_text((title + "\n\n" if title else "") + d.get("text", ""))
    cases = [SearchCase(queries[q], sorted(f"{_safe(d)}.txt" for d in qrels[q]), "beir", id=f"beir-{q}", modality="text")
             for q in chosen]
    (out / "cases/search.json").write_text(json.dumps(dump_search(cases), indent=1))
    manifest = manifest_of(out / "corpus")
    (out / "MANIFEST.json").write_text(json.dumps(
        {"suite": f"beir:{src.name}", "version": VERSION, "seed": seed, "files": manifest}, indent=1, sort_keys=True))
    lock = src.parent / "fetch.lock.json" if (src.parent / "fetch.lock.json").exists() else src / "fetch.lock.json"
    params = {"seed": seed, "split": split}
    if lock.exists():
        params["source_lock"] = hashlib.sha256(lock.read_bytes()).hexdigest()[:16]    # which fetched bytes it came from
    return Suite(f"beir:{src.name}", VERSION, out / "corpus", cases, [], manifest, params)
