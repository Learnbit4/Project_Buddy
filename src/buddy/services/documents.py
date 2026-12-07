from __future__ import annotations

from pathlib import Path

from buddy.adapters.registry import build_llm
from buddy.core.cancel import CancelToken
from buddy.core.config import Settings, load_settings
from buddy.core.events import Progress, ProgressCallback
from buddy.core.ports import LLMClient
from buddy.ingestion.documents import load_document
from buddy.services.store import SessionStore
from buddy.services.summarize import SummaryRun, summarize_session


def analyze_document(
    path: Path | str,
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
    *,
    cfg: Settings | None = None,
    llm: LLMClient | None = None,
    include_transcript: bool = False,
    source_label: str | None = None,
) -> SummaryRun:
    """Document -> Session -> analysis -> report.pdf under data/sessions/<id>/."""
    cfg = cfg or load_settings()
    path = Path(path)
    if on_progress:
        on_progress(Progress("ingest", 0, 1, path.name))
    session = load_document(path)  # fails here (scanned PDF, bad type) before anything is created on disk
    if on_progress:
        on_progress(Progress("ingest", 1, 1, f"{len(session.segments)} segments"))

    llm = llm or build_llm(cfg)
    store = SessionStore(cfg.data_dir)
    store.create(session, source_path=source_label or str(path.resolve()))
    try:
        return summarize_session(
            session,
            llm=llm,
            cfg=cfg,
            store=store,
            on_progress=on_progress,
            cancel=cancel,
            include_transcript=include_transcript,
        )
    finally:
        llm.unload()  # frees a local Ollama model on this 8 GB machine; no-op for cloud
