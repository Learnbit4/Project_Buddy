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


_STOP = frozenset(
    "the a an to of for on by at in and or with about before after into from that this it its is be will would "
    "should can could please also then we you i they he she them us our your their my me up out as are was".split()
)


def _stem(w: str) -> str:
    """Crude stemmer: send/sends/sending and update/updated/updating compare equal."""
    for suffix in ("ing", "ed", "s"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            w = w[: -len(suffix)]
            break
    return w[:-1] if w.endswith("e") and len(w) > 3 else w


def _tokens(text: str | None) -> frozenset[str]:
    return frozenset(_stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 1 and w not in _STOP)


content_tokens = _tokens  # public: stemmed content words (no stopwords)


def _task_tokens(item: ActionItem) -> frozenset[str]:
    """Task words minus the item's own deadline words: 'books the venue by the fifteenth' == 'book the venue'."""
    return _tokens(item.task) - _tokens(item.deadline_or_context)


def _same_person(a: str | None, b: str | None) -> bool:
    return not a or not b or _norm(a) == _norm(b)


def _is_duplicate(a: ActionItem, b: ActionItem, threshold: float) -> bool:
    if not _same_person(a.owner, b.owner):
        return False  # same words, different people: both stay
    if fuzz.token_sort_ratio(_norm(a.task), _norm(b.task)) >= threshold:
        return True
    ta, tb = _task_tokens(a), _task_tokens(b)
    if min(len(ta), len(tb)) < 2:
        return False
    # Overlap coefficient: a short task contained in a longer one is the same task (recaps, restatements).
    # 0.75 keeps "send the report to Alice" and "...to Bob" apart.
    return len(ta & tb) / min(len(ta), len(tb)) >= 0.75


def _combine(a: ActionItem, b: ActionItem) -> ActionItem:
    """Keep the earliest mention (the original commitment); fill its gaps from the other."""
    keep, other = (a, b) if timestamp_key(a.timestamp) <= timestamp_key(b.timestamp) else (b, a)
    update: dict = {}
    if not keep.owner and other.owner:
        update["owner"] = other.owner
    if not keep.deadline_or_context and other.deadline_or_context:
        update["deadline_or_context"] = other.deadline_or_context
    if not keep.quote and other.quote:
        update["quote"] = other.quote
        update["timestamp"] = other.timestamp
    return keep.model_copy(update=update) if update else keep


def _drop_covered_compounds(items: list[ActionItem]) -> list[ActionItem]:
    """'update the budget and email the client' is redundant when both halves are tasks of their own."""
    out: list[ActionItem] = []
    for i, item in enumerate(items):
        parts = [_tokens(p) for p in re.split(r"\s+and\s+", item.task, flags=re.IGNORECASE)]
        covered = len(parts) >= 2 and all(
            len(part) >= 2
            and any(len(part & _task_tokens(o)) / len(part) >= 0.75 for j, o in enumerate(items) if j != i)
            for part in parts
        )
        if not covered:
            out.append(item)
    return out


def sort_by_timestamp(items: list[ActionItem]) -> list[ActionItem]:
    return sorted(items, key=lambda it: timestamp_key(it.timestamp))  # stable: ties keep their order


def merge_action_items(items: list[ActionItem], threshold: float = 85.0) -> list[ActionItem]:
    """Collapse the same task mentioned twice (chunk overlap, recaps). Order is not final: sort after verify."""
    kept: list[ActionItem] = []
    for item in items:
        for i, existing in enumerate(kept):
            if _is_duplicate(item, existing, threshold):
                kept[i] = _combine(existing, item)
                break
        else:
            kept.append(item)
    return _drop_covered_compounds(kept)


def merge_strings(texts: list[str], threshold: float = 85.0) -> list[str]:
    kept: list[str] = []
    for text in texts:
        t = _norm(text)
        if t and not any(fuzz.token_sort_ratio(t, _norm(k)) >= threshold for k in kept):
            kept.append(text)
    return kept
