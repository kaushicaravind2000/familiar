"""The data the harness passes around. Plain dataclasses that round-trip to JSON, so a trace on disk is the whole truth
of a run and can be scored again later without running any model."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Hit:
    """One ranked result. `locator` is a 0-based page or slide; `seconds` is where a sound window or frame starts."""
    path: str                       # relative to the corpus folder
    score: float = 0.0
    kind: str = "file"              # file | text | page | page_image | frame | audio
    locator: int | None = None
    seconds: float | None = None


@dataclass
class SearchTrace:
    q: str
    hits: list[Hit]
    ms: float = 0.0
    error: str | None = None
    unsupported: bool = False       # the system can't do this kind of case (e.g. pictures): not scored as zero


@dataclass
class AskTrace:
    conversation: str
    index: int
    question: str
    answer: str
    cited_paths: list[str] = field(default_factory=list)   # files of the passages the answer cites
    unsupported_claim: bool = False                        # the system's own "not from your files" flag
    standalone: str | None = None                          # the question as rewritten, when the system does that
    seconds: float = 0.0
    error: str | None = None
    unsupported: bool = False


def to_dict(obj) -> dict:
    return asdict(obj)


def hit_from(d: dict) -> Hit:
    return Hit(**d)


def search_trace_from(d: dict) -> SearchTrace:
    return SearchTrace(**{**d, "hits": [hit_from(h) for h in d["hits"]]})


def ask_trace_from(d: dict) -> AskTrace:
    return AskTrace(**d)
