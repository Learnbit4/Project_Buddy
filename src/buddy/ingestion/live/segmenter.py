from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np


@dataclass(frozen=True)
class VadConfig:
    sample_rate: int = 16000
    frame_ms: int = 30
    silence_ms: int = 600  # silence that closes a segment once it is at least min_segment_s long
    min_segment_s: float = 10.0  # shorter segments wait for more speech: Whisper bills a full 30 s window per call
    long_silence_ms: int = 2500  # a pause this long closes the segment whatever its length
    min_speech_ms: int = 300  # shorter bursts are dropped (clicks, coughs)
    pad_ms: int = 150  # context kept around speech
    max_segment_s: float = 25.0
    cut_window_s: float = 3.0  # at the cap, cut at the quietest frame inside this window
    margin_db: float = 10.0  # speech must exceed the noise floor by this much
    min_speech_db: float = -45.0  # absolute floor for the threshold
    gap_s: float = 0.25  # a jump in timestamps larger than this is treated as silence


class SpeechSegment(NamedTuple):
    pcm: bytes  # 16 kHz mono int16
    t_start: float  # seconds since capture started


def _db(frame: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(np.square(frame.astype(np.float32) / 32768.0))))
    return 20 * np.log10(rms) if rms > 0 else -90.0


class VadSegmenter:
    """Energy-based VAD for one audio stream: cuts on silence, caps length, never writes to disk.

    Deliberately simple (CPU is scarce); Whisper's own vad_filter removes what slips through.
    """

    def __init__(self, cfg: VadConfig = VadConfig()):
        self.cfg = cfg
        self._n = cfg.sample_rate * cfg.frame_ms // 1000
        self._frame_s = cfg.frame_ms / 1000
        self._silence_frames = max(1, cfg.silence_ms // cfg.frame_ms)
        self._long_silence_frames = max(self._silence_frames, cfg.long_silence_ms // cfg.frame_ms)
        self._min_frames = int(cfg.min_segment_s / self._frame_s)
        self._min_voiced = max(1, cfg.min_speech_ms // cfg.frame_ms)
        self._pad_frames = cfg.pad_ms // cfg.frame_ms
        self._max_frames = int(cfg.max_segment_s / self._frame_s)
        self._cut_frames = int(cfg.cut_window_s / self._frame_s)
        self._reset()

    def _reset(self) -> None:
        self._carry = np.empty(0, dtype=np.int16)
        self._t: float | None = None  # capture time of the next frame to be cut from carry
        self._floor = getattr(self, "_floor", None)  # noise floor survives flushes
        self._pre: deque = deque(maxlen=self._pad_frames + 2)
        self._frames: list[tuple[np.ndarray, float, bool]] = []
        self._seg_t0 = 0.0
        self._in_speech = False
        self._speech_run = 0
        self._silence_run = 0

    @property
    def in_speech(self) -> bool:
        return self._in_speech

    def feed(self, pcm: bytes, t_start: float) -> list[SpeechSegment]:
        out: list[SpeechSegment] = []
        if self._t is not None and t_start - (self._t + len(self._carry) / self.cfg.sample_rate) > self.cfg.gap_s:
            out += self.flush()  # capture paused (loopback delivers nothing while silent)
        if self._t is None:
            self._t = t_start
        self._carry = np.concatenate([self._carry, np.frombuffer(pcm, dtype=np.int16)])
        while len(self._carry) >= self._n:
            frame, self._carry = self._carry[: self._n], self._carry[self._n :]
            out += self._frame(frame)
            self._t += self._frame_s
        return out

    def tick(self, idle_s: float) -> list[SpeechSegment]:
        """Call when no audio has arrived for idle_s: closes a segment that would otherwise hang open."""
        if not self._in_speech:
            return []
        needed = self.cfg.silence_ms if len(self._frames) >= self._min_frames else self.cfg.long_silence_ms
        return self.flush() if idle_s >= needed / 1000 + 0.15 else []

    def flush(self) -> list[SpeechSegment]:
        out = self._close(trim_silence=True) if self._in_speech else []
        self._reset()
        return out

    # ---- internals
    def _frame(self, frame: np.ndarray) -> list[SpeechSegment]:
        e = _db(frame)
        if self._floor is None:
            self._floor = -60.0  # typical room noise; never seeded from a frame that may be speech
        voiced = e > max(self.cfg.min_speech_db, self._floor + self.cfg.margin_db)
        if e < self._floor:
            self._floor += (e - self._floor) * 0.05  # follow quieter noise quickly
        elif not voiced and not self._in_speech:
            self._floor += (e - self._floor) * 0.001  # drift up slowly, never while speaking
        t = self._t
        if not self._in_speech:
            self._pre.append((frame, t, voiced))
            self._speech_run = self._speech_run + 1 if voiced else 0
            if self._speech_run >= 2:
                self._frames = [(f, ft, v) for f, ft, v in self._pre]
                self._seg_t0 = self._frames[0][1]
                self._in_speech, self._silence_run, self._pre = True, 0, deque(maxlen=self._pad_frames + 2)
            return []
        self._frames.append((frame, t, voiced))
        self._silence_run = 0 if voiced else self._silence_run + 1
        long_enough = len(self._frames) >= self._min_frames
        if self._silence_run >= (self._silence_frames if long_enough else self._long_silence_frames):
            out = self._close(trim_silence=True)
            self._in_speech, self._speech_run, self._frames = False, 0, []
            return out
        if len(self._frames) >= self._max_frames:
            return self._split_at_quietest()
        return []

    def _emit(self, frames: list) -> list[SpeechSegment]:
        if sum(1 for _, _, v in frames if v) < self._min_voiced:
            return []
        pcm = np.concatenate([f for f, _, _ in frames]).tobytes()
        return [SpeechSegment(pcm, frames[0][1])]

    def _close(self, trim_silence: bool) -> list[SpeechSegment]:
        frames = self._frames
        if trim_silence:
            trailing = 0
            for _, _, v in reversed(frames):
                if v:
                    break
                trailing += 1
            frames = frames[: len(frames) - max(0, trailing - self._pad_frames)]
        return self._emit(frames)

    def _split_at_quietest(self) -> list[SpeechSegment]:
        window = self._frames[-self._cut_frames :]
        energies = [_db(f) for f, _, _ in window]
        cut = len(self._frames) - len(window) + int(np.argmin(energies)) + 1
        head, tail = self._frames[:cut], self._frames[cut:]
        self._frames = tail
        return self._emit(head)
