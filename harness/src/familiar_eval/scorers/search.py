"""Scoring one search case from its trace. A port of Familiar's `fam eval` (Sources/fam/Eval.swift), as pure functions:
no model, no files, no clock, so a saved trace can be scored again after the rules change."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from ..cases import Place, SearchCase
from ..model import Hit, SearchTrace

AUDIO_WINDOW = 10.0       # seconds one sound window covers (Familiar: MediaReader.window)
FRAME_SLACK = 3.0         # a video frame counts within this many seconds of the range


@dataclass
class SearchScore:
    key: str
    tag: str
    expected_files: int
    ranks: list[int]                  # 1-based ranks of the expected files that were found
    recall1: float = 0.0
    recall5: float = 0.0
    recall10: float = 0.0
    reciprocal_rank: float = 0.0
    ndcg10: float = 0.0
    location: bool | None = None      # right page or moment, when the case names one
    absent_shown: list[str] = field(default_factory=list)
    margin: float = 0.0               # best right score minus best wrong one
    ms: float = 0.0
    cluster: str = ""
    unsupported: bool = False
    top: list[str] = field(default_factory=list)
    error: str | None = None          # the system failed on this case: scored as zero, not left out

    @property
    def scored(self) -> bool:
        """Cases with right answers to find. Others only check what must not appear."""
        return self.expected_files > 0 and not self.unsupported

    def to_dict(self) -> dict:
        return asdict(self)


def located(hit: Hit, place: Place, window: float = AUDIO_WINDOW) -> bool:
    """Whether the hit points where the case says: a page or slide, or a moment."""
    if place.page is not None:
        return hit.kind in ("page", "page_image") and hit.locator == place.page
    if place.start is None or place.end is None or hit.seconds is None:
        return False
    if hit.kind == "frame":
        return place.start - FRAME_SLACK <= hit.seconds <= place.end + FRAME_SLACK
    overlap = min(hit.seconds + window, place.end) - max(hit.seconds, place.start)
    return overlap >= min(window, place.end - place.start) / 2


def score_search(case: SearchCase, trace: SearchTrace, segments: dict | None = None) -> SearchScore:
    cluster = case.cluster or case.key
    if trace.error:
        # A crash is a failure, not "can't do this": it scores zero and stays in the averages. Only a system
        # declaring the case unsupported is left out.
        return SearchScore(case.key, case.tag, len(case.expect), [], ms=trace.ms, cluster=cluster,
                           error=trace.error)
    if trace.unsupported:
        return SearchScore(case.key, case.tag, len(case.expect), [], ms=trace.ms, cluster=cluster,
                           unsupported=True)
    wanted = case.wanted(segments)
    # One rank per file: the same file returned again (another page, chunk or window) is not another right
    # answer, and counting it again pushed recall and nDCG above 1. Keep each file's first, best-ranked hit.
    hits: list[Hit] = []
    seen: set[str] = set()
    for hit in trace.hits:
        if hit.path not in seen:
            seen.add(hit.path)
            hits.append(hit)
    paths = [h.path for h in hits]
    ranks: list[int] = []
    location: bool | None = None
    for i, hit in enumerate(hits):
        if hit.path in wanted:
            ranks.append(i + 1)
            place = wanted[hit.path]
            if location is None and i < 10 and place is not None:
                location = located(hit, place)
    if location is None and any(p is not None for p in wanted.values()):
        location = False                                  # named a place, never found

    expected = len(wanted)

    def recall(k: int) -> float:
        return 0.0 if expected == 0 else sum(r <= k for r in ranks) / min(expected, k)

    dcg = sum(1 / math.log2(r + 1) for r in ranks if r <= 10)
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(expected, 10) + 1))
    # With nothing expected the whole list is checked; otherwise only the first ten, which is what a person sees.
    seen = paths if not case.expect else paths[:10]
    absent_shown = [a for a in case.absent if a in seen]
    best_right = next((h.score for h in hits if h.path in wanted), 0.0)
    best_wrong = next((h.score for h in hits if h.path not in wanted), 0.0)
    return SearchScore(
        key=case.key, tag=case.tag, expected_files=expected, ranks=ranks,
        recall1=recall(1), recall5=recall(5), recall10=recall(10),
        reciprocal_rank=1 / ranks[0] if ranks else 0.0,
        ndcg10=dcg / ideal if ideal > 0 else 0.0,
        location=location, absent_shown=absent_shown, margin=best_right - best_wrong,
        ms=trace.ms, cluster=cluster, top=paths[:3])
