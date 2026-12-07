from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from buddy.core.config import Settings
from buddy.core.results import AnalysisResult
from buddy.core.schema import Segment
from buddy.services.sessions import resolve_session_id
from buddy.services.store import SessionStore


@dataclass(frozen=True)
class SessionView:
    meta: dict
    result: AnalysisResult | None
    segments: list[Segment]
    report_path: Path | None


def load_view(cfg: Settings, ref: str) -> SessionView:
    """Everything a UI needs to show one saved session. Raises AnalysisError for an unknown id."""
    store = SessionStore(cfg.data_dir)
    sid = resolve_session_id(store, ref)
    session = store.read_session(sid)
    return SessionView(store.read_meta(sid), store.read_result(sid), session.segments, store.report_path(sid))
