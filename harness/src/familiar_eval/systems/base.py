"""What the harness needs from a system under test. Anything with these methods can be evaluated: a Python function
over a folder, a local llama.cpp server, a hosted API, or Familiar's own `fam` tool."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from ..model import AskTrace, Hit, SearchTrace


class Unsupported(Exception):
    """Raised by a system for a case it cannot do (pictures with a text-only model). Scored as 'not supported',
    never as zero: a missing ability is not a wrong answer."""


@runtime_checkable
class System(Protocol):
    name: str
    capabilities: set[str]        # any of: "search", "ask"
    modalities: set[str]          # any of: text, pdf, office, image, audio, video

    def describe(self) -> dict: ...                       # model names, revisions, settings: goes in the report
    def index(self, corpus: Path) -> None: ...
    def search(self, query: str) -> list[Hit]: ...
    def ask(self, question: str, history: list[tuple[str, str]], conversation: str, index: int) -> AskTrace: ...
    def close(self) -> None: ...


class BaseSystem:
    name = "base"
    capabilities: set[str] = {"search"}
    modalities: set[str] = {"text"}

    def describe(self) -> dict:
        return {"name": self.name}

    def index(self, corpus: Path) -> None:
        raise NotImplementedError

    def search(self, query: str) -> list[Hit]:
        raise NotImplementedError

    def ask(self, question, history, conversation, index) -> AskTrace:
        raise Unsupported("this system does not answer questions")

    def close(self) -> None:
        pass
