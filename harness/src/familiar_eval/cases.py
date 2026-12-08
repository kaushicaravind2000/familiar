"""Loading and checking cases. The formats are Familiar's own (evals/core.json, evals/conversations.json) with a few
optional extras (id, cluster, modality, why), so the existing files validate unchanged."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

import jsonschema


class CaseError(Exception):
    """A cases file that can't be used; the message says where and what to change."""


def _schema(name: str) -> dict:
    return json.loads(resources.files("familiar_eval.schema").joinpath(name).read_text())


def _validate(data: dict, schema_name: str, where: str) -> None:
    errors = sorted(jsonschema.Draft202012Validator(_schema(schema_name)).iter_errors(data), key=lambda e: list(e.path))
    if errors:
        lines = [f"  {'/'.join(str(p) for p in e.absolute_path) or '(top)'}: {e.message}" for e in errors[:8]]
        more = f"\n  … and {len(errors) - 8} more" if len(errors) > 8 else ""
        raise CaseError(f"{where} is not a valid cases file:\n" + "\n".join(lines) + more)


@dataclass(frozen=True)
class Place:
    """Where in a file a right answer is: a page or slide (0-based here, 1-based in the files), or a range of seconds."""
    page: int | None = None
    start: float | None = None
    end: float | None = None


@dataclass
class SearchCase:
    q: str
    expect: list[str]
    tag: str
    absent: list[str] = field(default_factory=list)
    id: str = ""
    cluster: str = ""
    modality: str = "text"
    why: str = ""

    @property
    def key(self) -> str:
        return self.id or self.q

    def wanted(self, segments: dict[str, list[list[float]]] | None = None) -> dict[str, Place | None]:
        """File → place (or None for 'anywhere in it'). `segments` maps a recording to its parts for '@segN'."""
        out: dict[str, Place | None] = {}
        for item in self.expect:
            seg = re.match(r"^(.*)@seg(\d+)$", item)
            if seg:
                file, n = seg.group(1), int(seg.group(2))
                parts = (segments or {}).get(file)
                if not parts or not 1 <= n <= len(parts):
                    raise CaseError(f"{item!r}: no part {n} listed for {file} (a <file>.segments.json beside the recording)")
                out[file] = Place(start=float(parts[n - 1][0]), end=float(parts[n - 1][1]))
                continue
            page = re.match(r"^(.*)#(\d+)$", item)
            if page:
                out[page.group(1)] = Place(page=int(page.group(2)) - 1)
                continue
            secs = re.match(r"^(.*)@(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$", item)
            if secs:
                out[secs.group(1)] = Place(start=float(secs.group(2)), end=float(secs.group(3)))
                continue
            out[item] = None
        return out


@dataclass
class Turn:
    q: str
    facts: list[list[str]] = field(default_factory=list)
    forbid: list[str] = field(default_factory=list)
    gold: list[str] = field(default_factory=list)
    none: bool = False
    why: str = ""


@dataclass
class Conversation:
    id: str
    turns: list[Turn]


@dataclass
class SearchCases:
    cases: list[SearchCase]
    base: str | None = None


def load_search(path: str | Path) -> SearchCases:
    path = Path(path)
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        raise CaseError(f"{path}: no such file") from None
    except json.JSONDecodeError as e:
        raise CaseError(f"{path}: not JSON ({e})") from None
    _validate(data, "search_cases.schema.json", str(path))
    cases = [SearchCase(**q) for q in data["queries"]]
    seen: set[str] = set()
    for c in cases:
        if c.key in seen:
            raise CaseError(f"{path}: two cases share the id or question {c.key!r}; ids must be unique")
        seen.add(c.key)
    return SearchCases(cases, data.get("base"))


def load_conversations(path: str | Path) -> list[Conversation]:
    path = Path(path)
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        raise CaseError(f"{path}: no such file") from None
    except json.JSONDecodeError as e:
        raise CaseError(f"{path}: not JSON ({e})") from None
    _validate(data, "conversations.schema.json", str(path))
    out = []
    for c in data["conversations"]:
        out.append(Conversation(c["id"], [Turn(**t) for t in c["turns"]]))
    ids = [c.id for c in out]
    if len(set(ids)) != len(ids):
        raise CaseError(f"{path}: conversation ids must be unique")
    return out


def check_against_corpus(cases: list[SearchCase], corpus: Path) -> list[str]:
    """Problems that would only show up mid-run: expected or must-not-appear files that aren't in the corpus."""
    problems = []
    for c in cases:
        for item in c.expect:
            name = re.sub(r"(#\d+|@seg\d+|@\d+(?:\.\d+)?-\d+(?:\.\d+)?)$", "", item)
            if not (corpus / name).exists():
                problems.append(f"{c.key!r}: expected file {name!r} is not in {corpus}")
        for name in c.absent:
            if not (corpus / name).exists():
                problems.append(f"{c.key!r}: must-not-appear file {name!r} is not in {corpus} (a trap that was never built)")
    return problems


def dump_search(cases: list[SearchCase]) -> dict:
    """The JSON form of cases, leaving out anything at its default so the file stays readable."""
    out = []
    for c in cases:
        d = {"q": c.q, "expect": c.expect, "tag": c.tag}
        for k in ("absent", "id", "cluster", "why"):
            if getattr(c, k):
                d[k] = getattr(c, k)
        if c.modality != "text":
            d["modality"] = c.modality
        out.append(d)
    return {"queries": out}


def dump_conversations(conversations: list[Conversation]) -> dict:
    out = []
    for c in conversations:
        turns = []
        for t in c.turns:
            d = {"q": t.q}
            for k in ("facts", "forbid", "gold", "why"):
                if getattr(t, k):
                    d[k] = getattr(t, k)
            if t.none:
                d["none"] = True
            turns.append(d)
        out.append({"id": c.id, "turns": turns})
    return {"conversations": out}
