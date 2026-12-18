"""Scoring one Ask turn from its trace. A port of `fam converse-eval` (Sources/fam/ConverseEval.swift).

Everything here is a programmatic check, not a model's opinion: the facts an answer must state, the claims that make it
wrong, whether it cites the right file, whether it refuses when the files don't have the answer, and whether it just
repeated its last answer. A judge model can sit beside these as a second opinion; it is never the ground truth."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from ..cases import Turn
from ..model import AskTrace


@dataclass
class AskScore:
    conversation: str
    index: int
    question: str
    correct: bool
    cited_right: bool | None = None       # None when the turn names no gold file
    repeated: bool = False
    refused: bool = False
    unsupported_claim: bool = False
    seconds: float = 0.0
    unsupported: bool = False             # the system can't answer questions
    answer: str = ""
    error: str | None = None              # the system failed on this turn: scored wrong, not left out

    @property
    def scored(self) -> bool:
        return not self.unsupported

    def to_dict(self) -> dict:
        return asdict(self)


def normalized(text: str) -> str:
    """Lowercased, curly quotes straightened, citations and the commas inside numbers (21,240; 10,00,000) removed."""
    s = text.lower().replace("’", "'")
    s = re.sub(r"\[\d+\]", " ", s)
    return re.sub(r"(?<=\d),(?=\d)", "", s)


def opening(text: str) -> str:
    """The first 100 characters, without citations or spacing differences."""
    t = re.sub(r"\[\d+\]", "", text.lower())
    return " ".join(t.split())[:100]


def refusal(text: str) -> bool:
    t = normalized(text)
    return "couldn't find" in t or "could not find" in t


def score_ask(turn: Turn, trace: AskTrace, previous_answer: str | None = None) -> AskScore:
    base = dict(conversation=trace.conversation, index=trace.index, question=turn.q, seconds=trace.seconds,
                answer=trace.answer)
    if trace.error:
        # A crash is a wrong answer, not "can't answer": it stays in the accuracy. Only a system declaring
        # Ask unsupported is left out.
        cited = False if turn.gold and not turn.none else None
        return AskScore(correct=False, cited_right=cited, error=trace.error, **base)
    if trace.unsupported:
        return AskScore(correct=False, unsupported=True, **base)
    text = normalized(trace.answer)
    refused = refusal(trace.answer)
    # A copy of the last answer for a different question is wrong even if it happens to contain the facts.
    repeated = (previous_answer is not None and opening(previous_answer) == opening(trace.answer)
                and opening(trace.answer) != "")
    if repeated:
        correct = False
    elif turn.none:
        correct = refused
    else:
        facts = all(any(normalized(alt) in text for alt in group) for group in turn.facts)
        forbidden = any(normalized(f) in text for f in turn.forbid)
        correct = facts and not forbidden and not refused
    cited_right = None
    if turn.gold and not turn.none:
        cited_right = any(p == g or p.endswith("/" + g) for p in trace.cited_paths for g in turn.gold)
    return AskScore(correct=correct, cited_right=cited_right, repeated=repeated, refused=refused,
                    unsupported_claim=trace.unsupported_claim and not turn.none, **base)
