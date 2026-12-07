from __future__ import annotations

import re
import threading
from typing import Callable

from buddy.core.cancel import CancelToken
from buddy.core.config import Settings
from buddy.core.errors import BuddyError, Cancelled
from buddy.core.events import Failed, Progress, SegmentAdded
from buddy.core.schema import Segment
from buddy.interfaces.web.jobs import JobBusy, JobManager
from buddy.services.meeting import MeetingSession

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class RecorderBusy(BuddyError):
    """A recording is already in progress."""


class Recorder:
    """Drives one MeetingSession for the web UI. States: idle -> recording -> stopping -> stopped."""

    def __init__(self, cfg: Settings, jobs: JobManager, meeting_factory: Callable[[Settings, str | None], MeetingSession] | None = None):
        self._cfg = cfg
        self._jobs = jobs
        self._factory = meeting_factory or (lambda c, title: MeetingSession(c, title=title))
        self._lock = threading.Lock()
        self._meeting: MeetingSession | None = None
        self._lines: list[Segment] = []
        self._errors: list[str] = []
        self._state = "idle"
        self._note = ""
        self._thread: threading.Thread | None = None
        self._cancel = CancelToken()
        self._title = ""
        self._session_id: str | None = None
        self._analysis_job: str | None = None

    # ---- commands
    def start(self, title: str | None) -> dict:
        with self._lock:
            if self._state in ("recording", "stopping"):
                raise RecorderBusy("A recording is already in progress.")
            clean = _CONTROL.sub("", title or "").strip()[:120] or None
            meeting = self._factory(self._cfg, clean)
            self._lines, self._errors, self._note = [], [], ""
            self._cancel, self._analysis_job = CancelToken(), None
            meeting.subscribe(self._on_event)
            meeting.start()  # raises AudioError / ConfigError / SessionBusy: nothing is left running
            self._meeting, self._state = meeting, "recording"
            self._session_id, self._title = meeting.session_id, clean or ""
        return self.status()

    def stop(self, analyze_after: bool) -> dict:
        with self._lock:
            if self._state != "recording" or self._meeting is None:
                raise RecorderBusy("There is no recording to stop.")
            self._state = "stopping"
            self._thread = threading.Thread(target=self._finish, args=(analyze_after,), name="web-stop", daemon=True)
            self._thread.start()
        return self.status()

    def skip_drain(self) -> bool:
        """Stop waiting for queued speech to be transcribed."""
        if self._state != "stopping":
            return False
        self._cancel.cancel()
        return True

    def shutdown(self) -> None:
        """Server is closing: end a running recording cleanly so the transcript and meta.json are complete."""
        if self._state == "recording":
            try:
                self.stop(False)
            except RecorderBusy:
                pass
        t = self._thread
        if t is not None:
            t.join(30)
            if t.is_alive():
                self._cancel.cancel()
                t.join(10)

    # ---- queries
    def status(self) -> dict:
        m = self._meeting
        stats = m.stats() if m else None
        state = self._state
        if stats and stats.state == "failed" and state == "stopped":
            state = "failed"
        return {
            "state": state,
            "session_id": self._session_id,
            "title": self._title,
            "elapsed_s": round(stats.elapsed_s, 1) if stats else 0,
            "segments": stats.segments if stats else 0,
            "lag_s": round(stats.lag_s, 1) if stats else 0,
            "remote_db": round(stats.remote_db) if stats else -90,
            "you_db": round(stats.you_db) if stats else -90,
            "stt_ready": stats.stt_ready if stats else False,
            "errors": list(self._errors),
            "note": self._note,
            "analysis_job": self._analysis_job,
        }

    def transcript(self, after: int) -> dict:
        with self._lock:
            lines = self._lines[max(0, after):]
            nxt = max(0, after) + len(lines)
        return {"lines": [{"timestamp": s.timestamp, "speaker": s.speaker_or_section, "text": s.text} for s in lines],
                "next": nxt}

    # ---- internals
    def _on_event(self, event) -> None:
        if isinstance(event, SegmentAdded):
            with self._lock:
                self._lines.append(event.segment)
        elif isinstance(event, Failed):
            self._errors.append(event.error)
        elif isinstance(event, Progress) and event.stage == "stt" and event.message and "failed" in event.message:
            self._errors.append(event.message)

    def _finish(self, analyze_after: bool) -> None:
        try:
            self._meeting.stop(self._cancel)
        except Cancelled as exc:
            self._note = str(exc)
        except Exception as exc:  # noqa: BLE001 - surface, never hang in "stopping"
            self._errors.append(f"Stopping failed: {exc}")
        self._state = "stopped"
        stats = self._meeting.stats()
        if analyze_after and self._session_id and stats.segments > 0 and not self._errors:
            try:
                self._analysis_job = self._jobs.start(self._session_id, True).id
            except JobBusy as exc:
                self._note = f"{self._note} Analysis not started: {exc}".strip()
