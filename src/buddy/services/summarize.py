from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from buddy.analysis.cleaner import clean_session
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
) -> SummaryRun:
    """Clean -> analyze -> render -> store. Shared by documents now and meetings later.

    The session must already exist in `store` (meta.json says "running")."""
    sid = session.session_id
    try:
        cleaned = clean_session(session)
        result = analyze(
            cleaned,
            llm,
            target_tokens=cfg.analysis_chunk_tokens,
            overlap_tokens=cfg.analysis_overlap_tokens,
            on_progress=on_progress,
            cancel=cancel,
        )
        if cancel:
            cancel.check()
        if on_progress:
            on_progress(Progress("export", 0, 1))
        store.save_result(sid, result)  # saved first: a render bug must not cost the LLM work
        pdf = render_report(cleaned, result, include_transcript=include_transcript)
        path = store.save_report(sid, pdf)
        store.update_meta(sid, status="done")
        if on_progress:
            on_progress(Progress("export", 1, 1))
        return SummaryRun(sid, result, path)
    except Cancelled:
        store.update_meta(sid, status="cancelled")
        raise
    except BuddyError as exc:
        store.update_meta(sid, status="failed", error=str(exc))
        raise
    except Exception as exc:  # noqa: BLE001 - record unexpected failures, then let them surface
        store.update_meta(sid, status="failed", error=repr(exc))
        raise
