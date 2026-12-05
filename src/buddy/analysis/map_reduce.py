from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from buddy.analysis import prompts
from buddy.analysis.chunker import Chunk, chunk_session, estimate_tokens
from buddy.analysis.merge import merge_action_items, merge_strings, sort_by_timestamp
from buddy.analysis.models import ChunkResult, ReduceResult
from buddy.analysis.quality import transcript_warnings
from buddy.analysis.verify import owner_supported, verify_items
from buddy.core.cancel import CancelToken
from buddy.core.errors import AnalysisError, ProviderError
from buddy.core.events import Progress, ProgressCallback
from buddy.core.ports import LLMClient
from buddy.core.results import ActionItem, AnalysisResult
from buddy.core.schema import Session

# Gemini counts hidden reasoning tokens against max_tokens, so leave generous headroom.
# For local Ollama this is only a ceiling: generation stops at EOS.
MAP_MAX_TOKENS = 4096
REDUCE_MAX_TOKENS = 2048
REDUCE_BUDGET_TOKENS = 3000  # above this, reduce hierarchically
MAX_TAKEAWAYS = 8
MAX_OPEN_QUESTIONS = 8
OPEN_PER_UNIT = 4  # open questions shown to the reduce step per chunk
MAX_CONSECUTIVE_PROVIDER_FAILURES = 2

M = TypeVar("M", bound=BaseModel)


class _BadJSON(ValueError):
    pass


def _parse(text: str, model: type[M]) -> M:
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    start, end = s.find("{"), s.rfind("}")
    if start == -1 or end <= start:
        raise _BadJSON("no JSON object found in the reply")
    try:
        data = json.loads(s[start : end + 1])
    except json.JSONDecodeError as exc:
        raise _BadJSON(f"invalid JSON ({exc})") from exc
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        detail = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'root'}: {e['msg']}" for e in exc.errors()[:3])
        raise _BadJSON(f"schema mismatch ({detail})") from exc


def _call_json(
    llm: LLMClient, system: str, user: str, model: type[M], max_tokens: int, cancel: CancelToken | None
) -> tuple[M | None, str]:
    """One call plus one retry with the validation error. (None, reason) if both replies are unusable."""
    hint = reason = ""
    for _ in range(2):
        reply = llm.complete(
            system, user + hint, max_tokens=max_tokens, json_mode=True, temperature=0.1, cancel=cancel
        )
        try:
            return _parse(reply.text, model), ""
        except _BadJSON as exc:
            reason = str(exc)
            hint = prompts.retry_hint(reason)
    return None, reason


def _bullets_result(text: str) -> ChunkResult:
    bullets = [m.group(1).strip() for m in re.finditer(r"^\s*[-*•]\s+(.+)$", text, re.MULTILINE)]
    bullets = [b for b in bullets if b][:8]
    if not bullets:
        bullets = [text.strip()[:500] or "(no usable output)"]
    return ChunkResult(summary=" ".join(bullets[:3]), takeaways=bullets)


def map_chunk(
    chunk: Chunk,
    total: int,
    session: Session,
    llm: LLMClient,
    cancel: CancelToken | None = None,
    known: list[ActionItem] | None = None,
) -> tuple[ChunkResult, str | bool]:
    """Analyse one chunk. Returns (result, degraded). Degraded is False, or the reason the JSON failed twice
    (the plain-bullet fallback ran and no action items were extracted)."""
    user = prompts.map_user(session.title, chunk.index + 1, total, chunk.text, known_tasks(known or []))
    parsed, reason = _call_json(llm, prompts.map_system(session.source_type), user, ChunkResult, MAP_MAX_TOKENS, cancel)
    if parsed is not None:
        items = [
            it.model_copy(
                update={
                    "verified": False,
                    "owner": it.owner if owner_supported(it.owner, it.quote or "", chunk.text) else None,
                }
            )
            for it in parsed.action_items
        ]
        return parsed.model_copy(update={"action_items": items}), False
    reply = llm.complete(
        prompts.bullets_system(session.source_type), user, max_tokens=1024, json_mode=False, cancel=cancel
    )
    result = _bullets_result(reply.text)
    return result.model_copy(update={"open_questions_or_risks": []}), reason or True


def known_tasks(items: list[ActionItem], limit: int = 40) -> list[str]:
    """Tasks already found in earlier chunks, so a recap or overlap is not extracted a second time."""
    return [f"{it.task} ({it.owner})" if it.owner else it.task for it in merge_action_items(items)[-limit:]]


@dataclass(frozen=True)
class _Unit:
    label: str
    text: str


def _notes(units: list[_Unit]) -> str:
    return "\n\n".join(f"[{u.label}]\n{u.text}" for u in units)


def _batches(units: list[_Unit], budget: int) -> list[list[_Unit]]:
    groups: list[list[_Unit]] = []
    current: list[_Unit] = []
    used = 0
    for u in units:
        t = estimate_tokens(u.text)
        if current and used + t > budget:
            groups.append(current)
            current, used = [], 0
        current.append(u)
        used += t
    if current:
        groups.append(current)
    return groups


def _reduce_units(
    units: list[_Unit],
    takeaway_pool: list[str],
    session: Session,
    llm: LLMClient,
    cancel: CancelToken | None,
    warnings: list[str],
) -> ReduceResult:
    """Hierarchical when the notes exceed REDUCE_BUDGET_TOKENS; the final call writes the summary."""
    condense_failed = False
    while sum(estimate_tokens(u.text) for u in units) > REDUCE_BUDGET_TOKENS and len(units) > 1:
        groups = _batches(units, REDUCE_BUDGET_TOKENS * 4 // 5)
        if len(groups) >= len(units):
            break
        merged: list[_Unit] = []
        for group in groups:
            if cancel:
                cancel.check()
            label = f"{group[0].label} to {group[-1].label}"
            part, _ = _call_json(
                llm,
                prompts.condense_system(session.source_type),
                prompts.reduce_user(session.title, _notes(group)),
                ReduceResult,
                REDUCE_MAX_TOKENS,
                cancel,
            )
            if part is None:
                condense_failed = True
                text = _notes(group)[: int(REDUCE_BUDGET_TOKENS * 3.5) // max(1, len(groups))]
            else:
                text = (part.executive_summary + "\n" + "\n".join(f"- {t}" for t in part.key_takeaways)
                        + "".join(f"\n? {q}" for q in part.open_questions_or_risks[:OPEN_PER_UNIT]))
            merged.append(_Unit(label, text))
        units = merged
    if condense_failed:
        warnings.append("Some intermediate summaries were truncated because the model returned unusable JSON.")

    final, _ = _call_json(
        llm,
        prompts.reduce_system(session.source_type),
        prompts.reduce_user(session.title, _notes(units)),
        ReduceResult,
        REDUCE_MAX_TOKENS,
        cancel,
    )
    if final is not None:
        return final
    warnings.append(
        "The executive summary was assembled from raw chunk summaries (the model returned unusable JSON)."
    )
    return ReduceResult(
        executive_summary=" ".join(u.text.split("\n")[0] for u in units)[:1800] or "(no summary)",
        key_takeaways=merge_strings(takeaway_pool)[:MAX_TAKEAWAYS],
    )


def _emit(cb: ProgressCallback | None, stage: str, done: int, total: int, message: str = "") -> None:
    if cb:
        cb(Progress(stage, done, total, message))


def analyze(
    session: Session,
    llm: LLMClient,
    *,
    target_tokens: int = 2200,
    overlap_tokens: int = 200,
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
) -> AnalysisResult:
    """Map-reduce over a CLEANED session. Quotes are verified against the same text."""
    chunks = chunk_session(session, target_tokens, overlap_tokens)
    if not chunks:
        raise AnalysisError("There is no text to analyze.")
    total = len(chunks)

    warnings: list[str] = transcript_warnings(session)  # garbage in must not look like a confident report
    items: list[ActionItem] = []
    units: list[_Unit] = []
    summaries: list[str] = []
    takeaway_pool: list[str] = []
    questions: list[str] = []
    degraded: list[tuple[str, str]] = []
    answered = 0
    failures = 0
    last_error = ""

    for chunk in chunks:
        if cancel:
            cancel.check()
        _emit(on_progress, "map", chunk.index, total, f"{chunk.start_label} to {chunk.end_label}")
        where = chunk.start_label if chunk.start_label == chunk.end_label else f"{chunk.start_label} to {chunk.end_label}"
        try:
            result, is_degraded = map_chunk(chunk, total, session, llm, cancel, items)
            failures = 0
        except ProviderError as exc:  # transient provider failure: skip the chunk, but fail fast on repeats
            failures += 1
            last_error = str(exc)
            warnings.append(f"Chunk {chunk.index + 1}/{total} ({where}) was skipped: {exc}")
            if failures >= MAX_CONSECUTIVE_PROVIDER_FAILURES:
                raise
            continue
        answered += 1
        if is_degraded:
            degraded.append((where, "" if is_degraded is True else str(is_degraded)))
        items.extend(result.action_items)
        takeaway_pool.extend(result.takeaways)
        questions.extend(result.open_questions_or_risks)
        body = result.summary
        if result.takeaways:
            body += "\n" + "\n".join(f"- {t}" for t in result.takeaways)
        body += "".join(f"\n? {q}" for q in result.open_questions_or_risks[:OPEN_PER_UNIT])
        if body.strip():  # an empty answer means "nothing new here" (e.g. a recap): nothing to summarise
            units.append(_Unit(where, body.strip()))
            summaries.append(result.summary)
    _emit(on_progress, "map", total, total)

    if not answered:
        raise ProviderError(f"Every chunk failed; no analysis was produced. Last error: {last_error}")
    if degraded:
        places = ", ".join(w for w, _ in degraded[:5]) + ("…" if len(degraded) > 5 else "")
        why = next((r for _, r in degraded if r), "")
        warnings.append(
            f"{len(degraded)} of {total} chunks ({places}) used the plain-bullet fallback"
            f"{f' because the model reply was unusable ({why})' if why else ''}: no action items were extracted from them."
        )
    if not units:
        return AnalysisResult(executive_summary="No substantive content was found in this text.",
                              action_items=[], warnings=warnings, chunks=total)

    if cancel:
        cancel.check()
    _emit(on_progress, "reduce", 0, 1)
    if len(units) == 1:
        reduced = ReduceResult(executive_summary=summaries[0] or "(no summary)", key_takeaways=takeaway_pool[:MAX_TAKEAWAYS])
    else:
        reduced = _reduce_units(units, takeaway_pool, session, llm, cancel, warnings)
    _emit(on_progress, "reduce", 1, 1)

    _emit(on_progress, "verify", 0, 1)
    verified = sort_by_timestamp(verify_items(merge_action_items(items), session))  # verify fixes timestamps
    _emit(on_progress, "verify", 1, 1)

    return AnalysisResult(
        executive_summary=reduced.executive_summary,
        key_takeaways=merge_strings(reduced.key_takeaways)[:MAX_TAKEAWAYS],
        action_items=verified,
        # The reduce step consolidates repeats across chunks; without it, fall back to a capped, deduped pool.
        open_questions_or_risks=merge_strings(reduced.open_questions_or_risks or questions)[:MAX_OPEN_QUESTIONS],
        warnings=warnings,
        chunks=total,
    )
