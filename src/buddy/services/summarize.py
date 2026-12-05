from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from buddy.analysis.cleaner import clean_session
from buddy.analysis.echo import drop_echo, echo_warning
from buddy.analysis.map_reduce import analyze
from buddy.core.cancel import CancelToken
from buddy.core.config import Settings
from buddy.core.errors import BuddyError, Cancelled
from buddy.core.events import Progress, ProgressCallback
from buddy.core.ports import LLMClient
from buddy.core.results import AnalysisResult
from buddy.core.schema import Session
from buddy.export.pdf_report import render_report
from buddy.services.store import SessionStore


@dataclass(frozen=True)
class SummaryRun:
    session_id: str
    result: AnalysisResult
    report_path: Path


def summarize_session(
    session: Session,
    *,
    llm: LLMClient,
    cfg: Settings,
    store: SessionStore,
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
    include_transcript: bool = False,
    keep_status_on_failure: bool = False,
) -> SummaryRun:
    """Clean -> analyze -> render -> store. Shared by documents now and meetings later.

    The session must already exist in `store`. With keep_status_on_failure (re-analysis of a saved
    meeting) a failed analysis records `analysis_error` and leaves the transcript's status alone."""
    sid = session.session_id
    try:
        deduped, echo = drop_echo(session)  # before merging turns: finer segments match better
        cleaned = clean_session(deduped)
        result = analyze(
            cleaned,
            llm,
            target_tokens=cfg.analysis_chunk_tokens,
            overlap_tokens=cfg.analysis_overlap_tokens,
            on_progress=on_progress,
            cancel=cancel,
        )
        if (note := echo_warning(echo)) is not None:
            result = result.model_copy(update={"warnings": [note, *result.warnings]})
        if cancel:
            cancel.check()
        if on_progress:
            on_progress(Progress("export", 0, 1))
        store.save_result(sid, result)  # saved first: a render bug must not cost the LLM work
        pdf = render_report(cleaned, result, include_transcript=include_transcript, model=cfg.llm_model)
        path = store.save_report(sid, pdf)
        store.update_meta(sid, status="done", error=None, analysis_error=None)
        if on_progress:
            on_progress(Progress("export", 1, 1))
        return SummaryRun(sid, result, path)
    except Cancelled:
        if not keep_status_on_failure:
            store.update_meta(sid, status="cancelled")
        raise
    except Exception as exc:  # noqa: BLE001 - record any failure, then let it surface
        if keep_status_on_failure:
            store.update_meta(sid, analysis_error=str(exc) if isinstance(exc, BuddyError) else repr(exc))
        else:
            store.update_meta(sid, status="failed", error=str(exc) if isinstance(exc, BuddyError) else repr(exc))
        raise
