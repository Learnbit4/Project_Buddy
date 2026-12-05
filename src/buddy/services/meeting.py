from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from buddy.adapters.audio.convert import rms_db
from buddy.adapters.registry import build_audio, check_stt_config
from buddy.core.cancel import CancelToken
from buddy.core.config import Settings
from buddy.core.errors import AudioError, BuddyError, Cancelled, SessionBusy
from buddy.core.events import EventCallback, Failed, Progress, SegmentAdded
from buddy.core.ports import AudioSource
from buddy.core.schema import Segment, Session
from buddy.ingestion.live.segmenter import SpeechSegment, VadConfig, VadSegmenter
from buddy.services.stt_worker import SubprocessSTT
from buddy.services.store import SessionStore, TranscriptWriter

_SPEAKER = {"remote": "Remote", "you": "You"}
_active_lock = threading.Lock()
_active: "MeetingSession | None" = None


def format_timestamp(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


@dataclass(frozen=True)
class MeetingStats:
    state: str  # idle | recording | stopping | stopped | failed
    elapsed_s: float
    segments: int
    pending: int  # speech segments captured but not yet transcribed
    remote_db: float
    you_db: float
    stt_ready: bool
    errors: int
    lag_s: float = 0.0  # seconds of captured speech still waiting for the transcriber
    stt_rtf: float | None = None  # transcribe time / audio time so far (<1 keeps up, >1 falls behind)


class MeetingSession:
    """Live capture -> VAD -> STT subprocess -> transcript.jsonl. No analysis here (Step 4).

    Events are delivered on worker threads; callbacks must be quick and thread-safe.
    """

    def __init__(
        self,
        cfg: Settings,
        *,
        title: str | None = None,
        audio: AudioSource | None = None,
        stt=None,
        store: SessionStore | None = None,
    ):
        self._cfg = cfg
        self._audio = audio
        self._stt = stt
        self._store = store or SessionStore(cfg.data_dir)
        self._session = Session(
            source_type="live_meeting", title=title or f"Meeting {datetime.now():%Y-%m-%d %H:%M}"
        )
        self._subs: list[EventCallback] = []
        self._lock = threading.Lock()
        self._stop_flag = threading.Event()
        self._state = "idle"
        self._segments = 0
        self._pending = 0
        self._pending_audio: dict[int, float] = {}
        self._stt_s = 0.0
        self._audio_s = 0.0
        self._seq = 0
        self._levels = {"remote": -90.0, "you": -90.0}
        self._ready = False
        self._errors = 0
        self._fatal: str | None = None
        self._t0 = 0.0
        self._duration = 0.0
        self._writer: TranscriptWriter | None = None
        self._capture: threading.Thread | None = None
        self._results: threading.Thread | None = None

    # ---- public API
    @property
    def session_id(self) -> str:
        return self._session.session_id

    @property
    def directory(self) -> Path:
        return self._store.session_dir(self._session.session_id)

    def subscribe(self, cb: EventCallback) -> None:
        self._subs.append(cb)

    def stats(self) -> MeetingStats:
        with self._lock:
            elapsed = (time.monotonic() - self._t0) if self._state in ("recording", "stopping") else self._duration
            return MeetingStats(self._state, elapsed, self._segments, self._pending,
                                self._levels["remote"], self._levels["you"], self._ready, self._errors,
                                sum(self._pending_audio.values()),
                                self._stt_s / self._audio_s if self._audio_s else None)

    def start(self) -> str:
        global _active
        with _active_lock:
            if _active is not None:
                raise SessionBusy("A meeting session is already active.")
            _active = self
        try:
            if self._stt is None:
                check_stt_config(self._cfg)
            self._audio = self._audio or build_audio(self._cfg)
            self._stt = self._stt or SubprocessSTT(SubprocessSTT.fields_from(self._cfg))
            self._store.create(self._session, status="recording")
            self._writer = TranscriptWriter(self._store.transcript_path(self.session_id))
            self._segmenters = {s: VadSegmenter(VadConfig(silence_ms=self._cfg.vad_silence_ms,
                                                          min_segment_s=self._cfg.min_segment_s,
                                                          long_silence_ms=self._cfg.vad_long_silence_ms,
                                                          max_segment_s=self._cfg.max_segment_s))
                                for s in ("remote", "you")}
            self._last_arrival = {"remote": time.monotonic(), "you": time.monotonic()}
            self._stt.start()  # model loads in the child while capture already runs
            self._t0 = time.monotonic()
            self._audio.start()
            self._state = "recording"
            self._results = threading.Thread(target=self._result_loop, name="buddy-results", daemon=True)
            self._capture = threading.Thread(target=self._capture_loop, name="buddy-capture", daemon=True)
            self._results.start()
            self._capture.start()
        except Exception as exc:
            self._teardown(status="failed", error=str(exc))
            raise
        return self.session_id

    def stop(self, cancel: CancelToken | None = None) -> Path:
        """Stop capturing, finish transcribing what was captured, close the files, end the STT process."""
        if self._state not in ("recording", "stopping"):
            return self.directory
        self._state = "stopping"
        self._stop_flag.set()
        if self._capture:
            self._capture.join()
        for stream, seg in self._flush_all():
            self._submit(stream, seg)
        self._stt.stop_input()
        dropped = 0
        while self._results and self._results.is_alive():
            self._results.join(0.25)
            if cancel is not None and cancel.cancelled:
                dropped = self._pending
                break
        status = "failed" if self._fatal else ("cancelled" if dropped else "stopped")
        self._teardown(status=status, error=self._fatal, dropped=dropped)
        if dropped:
            raise Cancelled(f"Stopped early: {dropped} captured segments were not transcribed.")
        return self.directory

    # ---- internals
    def _emit(self, event) -> None:
        for cb in list(self._subs):
            try:
                cb(event)
            except Exception:  # noqa: BLE001 - a bad subscriber must not kill capture
                pass

    def _submit(self, stream: str, seg: SpeechSegment) -> None:
        with self._lock:
            self._seq += 1
            self._pending += 1
            self._pending_audio[self._seq] = len(seg.pcm) / 32000
            seq = self._seq
        self._stt.submit(seq, stream, seg.t_start, seg.pcm)

    def _flush_all(self) -> list[tuple[str, SpeechSegment]]:
        return [(s, seg) for s, v in self._segmenters.items() for seg in v.flush()]

    def _capture_loop(self) -> None:
        try:
            while not self._stop_flag.is_set():
                chunk = self._audio.read(timeout=0.2)
                now = time.monotonic()
                if chunk is not None:
                    self._last_arrival[chunk.stream] = now
                    self._levels[chunk.stream] = rms_db(chunk.pcm)
                    for seg in self._segmenters[chunk.stream].feed(chunk.pcm, chunk.t_start):
                        self._submit(chunk.stream, seg)
                for stream, v in self._segmenters.items():
                    for seg in v.tick(now - self._last_arrival[stream]):
                        self._submit(stream, seg)
                    if now - self._last_arrival[stream] > 1.0:
                        self._levels[stream] = -90.0  # loopback sends nothing while silent
        except BuddyError as exc:
            self._fatal = str(exc)
            self._emit(Failed(str(exc)))
        except Exception as exc:  # noqa: BLE001
            self._fatal = f"capture crashed: {exc!r}"
            self._emit(Failed(self._fatal))

    def _result_loop(self) -> None:
        while True:
            msg = self._stt.get(timeout=0.5)
            if msg is None:
                if not self._stt.alive():
                    self._fatal = self._fatal or "The transcription process stopped unexpectedly."
                    self._emit(Failed(self._fatal))
                    return
                continue
            kind = msg[0]
            if kind == "ready":
                self._ready = True
                self._emit(Progress("stt", 1, 1, "speech model loaded"))
            elif kind == "fatal":
                self._fatal = msg[1]
                self._emit(Failed(msg[1]))
                return
            elif kind == "closed":
                return
            elif kind == "error":
                with self._lock:
                    self._pending -= 1
                    self._pending_audio.pop(msg[1], None)
                    self._errors += 1
                self._emit(Progress("stt", 0, 0, f"segment at {format_timestamp(msg[3])} failed: {msg[4]}"))
            elif kind == "done":
                _, seq, stream, t_start, utts, *timing = msg
                with self._lock:
                    self._pending -= 1
                    self._pending_audio.pop(seq, None)
                    if timing:
                        self._stt_s += timing[0]
                        self._audio_s += timing[1]
                for start, _end, text in utts:
                    text = text.strip()
                    if not re.search(r"\w", text):
                        continue
                    seg = Segment(timestamp=format_timestamp(t_start + start),
                                  speaker_or_section=_SPEAKER[stream], text=text)
                    self._writer.write(seg)
                    with self._lock:
                        self._segments += 1
                    self._emit(SegmentAdded(seg))

    def _teardown(self, *, status: str, error: str | None = None, dropped: int = 0) -> None:
        global _active
        self._stop_flag.set()
        self._duration = (time.monotonic() - self._t0) if self._t0 else 0.0
        try:
            if self._audio is not None:
                self._audio.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._stt is not None:
                self._stt.close()
        except Exception:  # noqa: BLE001
            pass
        if self._writer:
            self._writer.close()
            if self._writer.error and not error:
                error, status = f"transcript write failed: {self._writer.error!r}", "failed"
        try:
            self._store.update_meta(self.session_id, status=status, error=error, segments=self._segments,
                                    duration_s=round(self._duration, 1), dropped_segments=dropped,
                                    audio_s=round(self._audio_s, 1), stt_s=round(self._stt_s, 1),
                                    stt_rtf=round(self._stt_s / self._audio_s, 2) if self._audio_s else None)
        except Exception:  # noqa: BLE001 - e.g. start() failed before the session dir existed
            pass
        self._state = status
        with _active_lock:
            if _active is self:
                _active = None
