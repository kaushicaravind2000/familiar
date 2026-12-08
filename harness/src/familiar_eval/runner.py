"""Running a system on a suite and scoring what came back.

Two steps, kept apart on purpose. `run` asks the system and saves every raw answer (a trace). `score` reads a trace and
applies the scorers. Because scoring is separate, a trace can be scored again after a rule changes without running a
model again, and a report can always be rebuilt from the trace beside it."""

from __future__ import annotations

import json
import platform
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from . import SCHEMA_VERSION, __version__
from .cases import CaseError, SearchCase, Turn
from .model import AskTrace, SearchTrace, ask_trace_from, search_trace_from, to_dict
from .scorers import AskScore, SearchScore, score_ask, score_search
from .suites.base import Suite
from .systems.base import System, Unsupported


@dataclass
class Trace:
    meta: dict
    search: dict[str, SearchTrace]          # case key → trace
    ask: list[AskTrace]


def _git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                             cwd=Path(__file__).parent, timeout=5)
        return out.stdout.strip() or None if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def metadata(system: System, suite: Suite, label: str) -> dict:
    return {
        "schema_version": SCHEMA_VERSION, "label": label, "harness_version": __version__,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_commit": _git_commit(),
        "python": sys.version.split()[0], "platform": platform.platform(), "machine": platform.machine(),
        "system": system.describe(),
        "suite": {"name": suite.name, "version": suite.version, "digest": suite.digest, "params": suite.params,
                  "search_cases": len(suite.search), "conversations": len(suite.conversations)},
    }


def run(system: System, suite: Suite, label: str = "run", tags: set[str] | None = None, repeat: int = 1,
        progress: Callable[[str], None] = lambda s: None) -> Trace:
    """Index the corpus, then ask every case. A case the system cannot do is recorded as unsupported, not failed."""
    started = time.time()
    progress(f"indexing {suite.corpus} …")
    system.index(suite.corpus)
    indexing = time.time() - started
    search: dict[str, SearchTrace] = {}
    cases = [c for c in suite.search if tags is None or c.tag in tags]
    for i, case in enumerate(cases, 1):
        if "search" not in system.capabilities or case.modality not in system.modalities:
            search[case.key] = SearchTrace(case.q, [], unsupported=True)
            continue
        t = time.time()
        try:
            hits = system.search(case.q)
            search[case.key] = SearchTrace(case.q, hits, ms=(time.time() - t) * 1000)
        except Unsupported:
            search[case.key] = SearchTrace(case.q, [], unsupported=True)
        except Exception as e:                       # one bad case must not lose the whole run
            search[case.key] = SearchTrace(case.q, [], ms=(time.time() - t) * 1000, error=f"{type(e).__name__}: {e}")
        if i % 25 == 0:
            progress(f"searched {i}/{len(cases)}")
    asks: list[AskTrace] = []
    for conv in suite.conversations:
        for rep in range(repeat):
            history: list[tuple[str, str]] = []
            cid = conv.id if repeat == 1 else f"{conv.id}#{rep + 1}"
            for index, turn in enumerate(conv.turns):
                try:
                    if "ask" not in system.capabilities:
                        raise Unsupported
                    trace = system.ask(turn.q, history, cid, index)
                except Unsupported:
                    trace = AskTrace(cid, index, turn.q, "", unsupported=True)
                except Exception as e:
                    trace = AskTrace(cid, index, turn.q, "", error=f"{type(e).__name__}: {e}")
                asks.append(trace)
                history.append((turn.q, trace.answer))
    meta = metadata(system, suite, label)
    meta["indexing_seconds"] = round(indexing, 2)
    meta["repeat"] = repeat
    return Trace(meta, search, asks)


def save_trace(trace: Trace, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"meta": trace.meta, "search": {k: to_dict(v) for k, v in trace.search.items()},
                                "ask": [to_dict(a) for a in trace.ask]}, indent=1))


def load_trace(path: Path) -> Trace:
    try:
        d = json.loads(path.read_text())
    except FileNotFoundError:
        raise CaseError(f"{path}: no such trace") from None
    version = d.get("meta", {}).get("schema_version")
    if version != SCHEMA_VERSION:
        raise CaseError(f"{path}: schema version {version}, this harness reads {SCHEMA_VERSION}")
    return Trace(d["meta"], {k: search_trace_from(v) for k, v in d["search"].items()},
                 [ask_trace_from(a) for a in d["ask"]])


@dataclass
class Scored:
    meta: dict
    search: list[SearchScore]
    ask: list[AskScore]


def _base_conversation(cid: str) -> str:
    return cid.split("#")[0]


def score(trace: Trace, suite: Suite) -> Scored:
    """Apply the scorers. `suite` supplies the cases (and, for recordings, the parts of each one)."""
    segments = {}
    for p in suite.corpus.rglob("*.segments.json"):
        segments[p.relative_to(suite.corpus).as_posix()[: -len(".segments.json")]] = json.loads(p.read_text())
    s_scores = []
    for case in suite.search:
        if case.key in trace.search:
            s_scores.append(score_search(case, trace.search[case.key], segments))
    turns = {c.id: c.turns for c in suite.conversations}
    a_scores, last = [], {}
    for t in trace.ask:
        conv = _base_conversation(t.conversation)
        turn: Turn | None = turns.get(conv, [None] * (t.index + 1))[t.index] if conv in turns else None
        if turn is None:
            continue
        a = score_ask(turn, t, last.get(t.conversation))
        last[t.conversation] = t.answer
        a_scores.append(a)
    return Scored(trace.meta, s_scores, a_scores)
