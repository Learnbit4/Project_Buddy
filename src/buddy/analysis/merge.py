from __future__ import annotations

import re

from rapidfuzz import fuzz

from buddy.core.results import ActionItem

_HMS = re.compile(r"^(\d+):(\d{2}):(\d{2})$")
_MS = re.compile(r"^(\d+):(\d{2})$")
_TRAILING_INT = re.compile(r"(\d+)\s*$")


def timestamp_key(ts: str | None) -> float:
    """Sortable value for "00:12:30", "Page 4", "Section 2". Unparseable sorts last."""
    if not ts:
        return float("inf")
    ts = ts.strip()
    if m := _HMS.match(ts):
        return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
    if m := _MS.match(ts):
        return int(m[1]) * 60 + int(m[2])
    if m := _TRAILING_INT.search(ts):
        return float(m[1])
    return float("inf")


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def _richness(item: ActionItem) -> tuple:
    return (bool(item.quote), bool(item.owner), bool(item.deadline_or_context), len(item.task))


def _same_person(a: str | None, b: str | None) -> bool:
    return not a or not b or _norm(a) == _norm(b)


def _combine(a: ActionItem, b: ActionItem) -> ActionItem:
    keep, other = (a, b) if _richness(a) >= _richness(b) else (b, a)
    update: dict = {}
    if not keep.owner and other.owner:
        update["owner"] = other.owner
    if not keep.deadline_or_context and other.deadline_or_context:
        update["deadline_or_context"] = other.deadline_or_context
    if not keep.quote and other.quote:
        update["quote"] = other.quote
        update["timestamp"] = other.timestamp
    return keep.model_copy(update=update) if update else keep


def merge_action_items(items: list[ActionItem], threshold: float = 85.0) -> list[ActionItem]:
    """Dedupe near-identical tasks (chunk overlap, repeated mentions), then sort by timestamp."""
    kept: list[ActionItem] = []
    for item in items:
        task = _norm(item.task)
        for i, existing in enumerate(kept):
            if _same_person(item.owner, existing.owner) and fuzz.token_sort_ratio(task, _norm(existing.task)) >= threshold:
                kept[i] = _combine(existing, item)
                break
        else:
            kept.append(item)
    return sorted(kept, key=lambda it: timestamp_key(it.timestamp))  # stable: ties keep chunk order


def merge_strings(texts: list[str], threshold: float = 85.0) -> list[str]:
    kept: list[str] = []
    for text in texts:
        t = _norm(text)
        if t and not any(fuzz.token_sort_ratio(t, _norm(k)) >= threshold for k in kept):
            kept.append(text)
    return kept
