from __future__ import annotations

import re

from rapidfuzz import fuzz

from buddy.core.results import ActionItem
from buddy.core.schema import Segment, Session

FIRST_PERSON = re.compile(r"\b(i'll|i\u2019ll|i will|i'm going to|i am going to|i can|i'd|let me)\b", re.IGNORECASE)
MIN_QUOTE_CHARS = 12
FUZZY_THRESHOLD = 90.0


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def owner_supported(owner: str | None, *haystacks: str) -> bool:
    """Accept an owner only if every word of the name appears in the quote or chunk text."""
    if not owner:
        return False
    words = re.findall(r"\w+", owner.lower())
    if not words:
        return False
    present: set[str] = set()
    for h in haystacks:
        present.update(re.findall(r"\w+", h.lower()))
    return all(w in present for w in words)


def _find(quote: str, segs: list[tuple[Segment, str]], hint_ts: str | None) -> Segment | None:
    near = [(s, n) for s, n in segs if hint_ts and s.timestamp == hint_ts]
    rest = [(s, n) for s, n in segs if not (hint_ts and s.timestamp == hint_ts)]
    for seg, norm in near + rest:  # exact match first, preferring the segment the model pointed at
        if quote in norm:
            return seg
    for group in (near, rest):
        best: tuple[float, Segment] | None = None
        for seg, norm in group:
            score = fuzz.partial_ratio(quote, norm, score_cutoff=FUZZY_THRESHOLD)
            if score and (best is None or score > best[0]):
                best = (score, seg)
        if best:
            return best[1]
    return None


def verify_items(items: list[ActionItem], session: Session) -> list[ActionItem]:
    """Fuzzy-match each quote against the analysed text. Sets `verified`; fixes the timestamp.

    Unmatched or too-short quotes stay unverified (flagged in the PDF), never dropped.
    """
    segs = [(s, _norm(s.text)) for s in session.segments]
    live = session.source_type == "live_meeting"
    out: list[ActionItem] = []
    for item in items:
        quote = _norm(item.quote or "")
        seg = _find(quote, segs, item.timestamp) if len(quote) >= MIN_QUOTE_CHARS else None
        if seg is not None:
            update: dict = {"verified": True, "timestamp": seg.timestamp}
            # The model is inconsistent about "You". If You said "I'll ...", the task is yours: decide in code.
            if live and not item.owner and seg.speaker_or_section == "You" and FIRST_PERSON.search(item.quote or ""):
                update["owner"] = "You"
            out.append(item.model_copy(update=update))
        else:
            out.append(item.model_copy(update={"verified": False}))
    return out
