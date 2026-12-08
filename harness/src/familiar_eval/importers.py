"""Reading reports the Swift tools wrote, so the app's own eval runs can be compared with anything else.

`fam eval --json` (search) and `fam converse-eval --json` (Ask) are turned into the harness's report format. Cases are
matched by question text (or id), so a Python run on the same cases can be compared with the app's own run."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import SCHEMA_VERSION, __version__
from .cases import CaseError
from .runner import Scored
from .scorers.ask import AskScore
from .scorers.search import SearchScore


def _meta(label: str, kind: str, src: dict, cases: int, conversations: int) -> dict:
    return {"schema_version": SCHEMA_VERSION, "label": label, "harness_version": __version__,
            "created": src.get("date") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "git_commit": None, "python": "-", "platform": "imported", "machine": "-",
            "system": {"name": f"familiar ({kind})", "profile": src.get("profile")},
            "suite": {"name": "fam-eval", "version": "imported", "digest": "external", "params": {},
                      "search_cases": cases, "conversations": conversations},
            "imported_from": kind}


def import_fam_eval(path: str | Path, label: str | None = None) -> Scored:
    path = Path(path)
    try:
        d = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError) as ex:
        raise CaseError(f"{path}: {ex}") from None
    if not isinstance(d, dict) or "outcomes" not in d:
        raise CaseError(f"{path}: not a `fam eval --json` report (no 'outcomes')")
    scores = []
    for o in d["outcomes"]:
        scores.append(SearchScore(
            key=o["q"], tag=o["tag"], expected_files=o["expectedFiles"], ranks=o["ranks"], recall1=o["recall1"],
            recall5=o["recall5"], recall10=o["recall10"], reciprocal_rank=o["reciprocalRank"], ndcg10=o["ndcg10"],
            location=o.get("location"), absent_shown=o.get("absentShown", []), margin=o.get("margin", 0.0),
            ms=o["milliseconds"], cluster=o["q"], top=o.get("top", [])))
    return Scored(_meta(label or d.get("label") or path.stem, "fam eval", d, len(scores), 0), scores, [])


def import_converse_eval(path: str | Path, label: str | None = None) -> Scored:
    path = Path(path)
    try:
        d = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError) as ex:
        raise CaseError(f"{path}: {ex}") from None
    if not isinstance(d, list) or (d and "conversation" not in d[0]):
        raise CaseError(f"{path}: not a `fam converse-eval --json` report (a list of turns)")
    asks = [AskScore(conversation=t["conversation"], index=t["index"], question=t["question"], correct=t["correct"],
                     cited_right=t.get("citedRight"), unsupported_claim=t.get("unsupported", False),
                     seconds=t.get("seconds", 0.0), answer=t.get("answer", "")) for t in d]
    return Scored(_meta(label or path.stem, "fam converse-eval", {}, 0, len({a.conversation for a in asks})), [], asks)


def import_fam(path: str | Path, label: str | None = None) -> Scored:
    """Either report, told apart by shape."""
    try:
        d = json.loads(Path(path).read_text())
    except (FileNotFoundError, json.JSONDecodeError) as ex:
        raise CaseError(f"{path}: {ex}") from None
    return import_converse_eval(path, label) if isinstance(d, list) else import_fam_eval(path, label)
