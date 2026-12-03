from __future__ import annotations

import json
import os
import queue
import threading
from datetime import datetime, timezone
from pathlib import Path

from buddy.core.results import AnalysisResult
from buddy.core.schema import Segment, Session


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TranscriptWriter:
    """One writer thread appends Segments to transcript.jsonl. Flushes each line, never fsyncs (HDD)."""

    _STOP = object()

    def __init__(self, path: Path):
        self._path = path
        self._q: queue.Queue = queue.Queue()
        self.error: Exception | None = None
        self._thread = threading.Thread(target=self._run, name="transcript-writer", daemon=True)
        self._thread.start()

    def write(self, segment: Segment) -> None:
        self._q.put(segment)

    def close(self, timeout: float = 10.0) -> None:
        self._q.put(self._STOP)
        self._thread.join(timeout)

    def _run(self) -> None:
        try:
            with self._path.open("a", encoding="utf-8", newline="\n") as f:
                while (item := self._q.get()) is not self._STOP:
                    f.write(item.model_dump_json() + "\n")
                    f.flush()
        except Exception as exc:  # noqa: BLE001 - surfaced through .error
            self.error = exc


class SessionStore:
    """The filesystem is the contract: data/sessions/<id>/{meta.json, transcript.jsonl, report.pdf}.

    result.json (the AnalysisResult) is stored beside them so a report can be re-rendered without the LLM.
    """

    def __init__(self, data_dir: Path):
        self._root = Path(data_dir) / "sessions"

    def session_dir(self, session_id: str) -> Path:
        return self._root / session_id

    def transcript_path(self, session_id: str) -> Path:
        return self.session_dir(session_id) / "transcript.jsonl"

    def create(self, session: Session, *, source_path: str | None = None, status: str = "running") -> Path:
        d = self.session_dir(session.session_id)
        d.mkdir(parents=True, exist_ok=True)
        with (d / "transcript.jsonl").open("w", encoding="utf-8", newline="\n") as f:
            for seg in session.segments:
                f.write(seg.model_dump_json() + "\n")
        self._write_json(
            d / "meta.json",
            {
                "session_id": session.session_id,
                "title": session.title,
                "source_type": session.source_type,
                "created_at": session.created_at,
                "source_path": source_path,
                "segments": len(session.segments),
                "status": status,
                "error": None,
                "updated_at": _now(),
            },
        )
        return d

    def update_meta(self, session_id: str, **fields) -> None:
        path = self.session_dir(session_id) / "meta.json"
        meta = json.loads(path.read_text(encoding="utf-8"))
        meta.update(fields, updated_at=_now())
        self._write_json(path, meta)

    def save_result(self, session_id: str, result: AnalysisResult) -> Path:
        path = self.session_dir(session_id) / "result.json"
        self._write_json(path, result.model_dump())
        return path

    def save_report(self, session_id: str, pdf: bytes) -> Path:
        path = self.session_dir(session_id) / "report.pdf"
        tmp = path.with_suffix(".pdf.tmp")
        tmp.write_bytes(pdf)
        os.replace(tmp, path)
        return path

    @staticmethod
    def _write_json(path: Path, data: dict) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)  # atomic: readers never see a half-written file
