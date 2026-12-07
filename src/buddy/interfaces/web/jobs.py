from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from buddy.core.cancel import CancelToken
from buddy.core.config import Settings
from buddy.core.errors import BuddyError, Cancelled
from buddy.core.events import Progress
from buddy.services.documents import analyze_document
from buddy.services.sessions import analyze_session


class JobBusy(BuddyError):
    """Another analysis is already running (one at a time: free-tier LLM limits, 8 GB RAM)."""


@dataclass
class Job:
    id: str
    session_id: str
    state: str = "running"  # running | done | failed | cancelled
    stage: str = "starting"
    done: int = 0
    total: int = 0
    message: str = ""
    error: str | None = None
    started: float = field(default_factory=time.monotonic)
    cancel: CancelToken = field(default_factory=CancelToken)

    def public(self) -> dict:
        return {"id": self.id, "session_id": self.session_id, "state": self.state, "stage": self.stage,
                "done": self.done, "total": self.total, "message": self.message, "error": self.error,
                "elapsed_s": round(time.monotonic() - self.started, 1)}


class JobManager:
    """Runs analyses in background threads, one at a time. In-memory: jobs end when the server stops."""

    def __init__(self, cfg: Settings, llm_factory=None):
        self._cfg = cfg
        self._llm_factory = llm_factory
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def start(self, session_id: str, include_transcript: bool) -> Job:
        with self._lock:
            if any(j.state == "running" for j in self._jobs.values()):
                raise JobBusy("Another analysis is running. Wait for it to finish or cancel it.")
            job = Job(uuid.uuid4().hex, session_id)
            self._jobs[job.id] = job
        threading.Thread(target=self._run, args=(job, include_transcript), name=f"analyze-{job.id[:6]}",
                         daemon=True).start()
        return job

    def start_document(self, path: Path, name: str, include_transcript: bool, cleanup: Callable[[], None]) -> Job:
        """Analyze an uploaded file. `cleanup` removes the temporary copy when the job ends, however it ends."""
        with self._lock:
            if any(j.state == "running" for j in self._jobs.values()):
                raise JobBusy("Another analysis is running. Wait for it to finish or cancel it.")
            job = Job(uuid.uuid4().hex, "")
            self._jobs[job.id] = job
        threading.Thread(target=self._run_document, args=(job, path, name, include_transcript, cleanup),
                         name=f"upload-{job.id[:6]}", daemon=True).start()
        return job

    def busy_with(self, session_id: str) -> bool:
        return any(j.state == "running" and j.session_id == session_id for j in self._jobs.values())

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if job is None or job.state != "running":
            return False
        job.cancel.cancel()
        return True

    def _run(self, job: Job, include_transcript: bool) -> None:
        def progress(p: Progress) -> None:
            job.stage, job.done, job.total, job.message = p.stage, p.done, p.total, p.message

        try:
            llm = self._llm_factory() if self._llm_factory else None
            analyze_session(job.session_id, progress, job.cancel, cfg=self._cfg, llm=llm,
                            include_transcript=include_transcript)
            job.state = "done"
        except Cancelled:
            job.state = "cancelled"
        except BuddyError as exc:
            job.state, job.error = "failed", str(exc)
        except Exception as exc:  # noqa: BLE001 - never leave a job "running" forever
            job.state, job.error = "failed", repr(exc)

    def _run_document(self, job: Job, path: Path, name: str, include_transcript: bool, cleanup: Callable[[], None]) -> None:
        def progress(p: Progress) -> None:
            job.stage, job.done, job.total, job.message = p.stage, p.done, p.total, p.message

        try:
            llm = self._llm_factory() if self._llm_factory else None
            run = analyze_document(path, progress, job.cancel, cfg=self._cfg, llm=llm,
                                   include_transcript=include_transcript, source_label=name)
            job.session_id, job.state = run.session_id, "done"
        except Cancelled:
            job.state = "cancelled"
        except BuddyError as exc:
            job.state, job.error = "failed", str(exc)
        except Exception as exc:  # noqa: BLE001
            job.state, job.error = "failed", repr(exc)
        finally:
            cleanup()
