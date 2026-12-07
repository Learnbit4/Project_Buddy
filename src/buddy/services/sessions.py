from __future__ import annotations

from buddy.adapters.registry import build_llm
from buddy.analysis.merge import timestamp_key
from buddy.core.cancel import CancelToken
from buddy.core.config import Settings, load_settings
from buddy.core.errors import AnalysisError
from buddy.core.events import Progress, ProgressCallback
from buddy.core.ports import LLMClient
from buddy.services.store import SessionStore
from buddy.services.summarize import SummaryRun, summarize_session


def list_sessions(cfg: Settings | None = None) -> list[dict]:
    """meta.json of every saved session, newest first."""
    return SessionStore((cfg or load_settings()).data_dir).list_meta()


def resolve_session_id(store: SessionStore, ref: str) -> str:
    """'latest', a full id, or a unique id prefix."""
    metas = store.list_meta()
    if not metas:
        raise AnalysisError("There are no saved sessions yet.")
    if ref == "latest":
        return metas[0]["session_id"]
    hits = [m["session_id"] for m in metas if m["session_id"].startswith(ref)]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise AnalysisError(f"No session matches {ref!r}. List them with: buddy --sessions")
    raise AnalysisError(f"{ref!r} matches {len(hits)} sessions; type more of the id.")


def analyze_session(
    ref: str,
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
    *,
    cfg: Settings | None = None,
    llm: LLMClient | None = None,
    include_transcript: bool = True,
) -> SummaryRun:
    """Post-meeting analysis of a saved transcript.jsonl -> result.json + report.pdf in the same folder."""
    cfg = cfg or load_settings()
    store = SessionStore(cfg.data_dir)
    sid = resolve_session_id(store, ref)
    if on_progress:
        on_progress(Progress("ingest", 0, 1, sid[:8]))
    session = store.read_session(sid)
    if not session.segments:
        raise AnalysisError("This session has no transcribed speech, so there is nothing to analyze.")
    # Remote and You results arrive from the transcriber out of order; the analysis needs time order.
    session = session.model_copy(update={"segments": sorted(session.segments, key=lambda s: timestamp_key(s.timestamp))})
    if on_progress:
        on_progress(Progress("ingest", 1, 1, f"{len(session.segments)} segments"))

    llm = llm or build_llm(cfg)
    try:
        return summarize_session(session, llm=llm, cfg=cfg, store=store, on_progress=on_progress, cancel=cancel,
                                 include_transcript=include_transcript, keep_status_on_failure=True)
    finally:
        llm.unload()


def confirm_phrase(meta: dict) -> str:
    """What the person must type to delete a session: its title (or the id start if it has none)."""
    return (meta.get("title") or "").strip() or str(meta["session_id"])[:8]


def delete_session(cfg: Settings, session_id: str, confirm: str) -> str:
    """Permanently delete one session folder (transcript, analysis, report). Needs the exact id and title."""
    store = SessionStore(cfg.data_dir)
    sid = resolve_session_id(store, session_id)
    if sid != session_id:
        raise AnalysisError("Use the full session id to delete a session.")
    if (confirm or "").strip() != confirm_phrase(store.read_meta(sid)):
        raise AnalysisError("The confirmation text does not match the session title. Nothing was deleted.")
    store.delete_session(sid)
    return sid
