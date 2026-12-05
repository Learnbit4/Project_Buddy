from __future__ import annotations

import queue
import threading
import time

import numpy as np

from buddy.core.ports import AudioChunk, Utterance

SR = 16000
_rng = np.random.default_rng(1)


def noise(seconds: float, amp: float = 0.1) -> bytes:
    return (_rng.normal(0, amp, int(seconds * SR)) * 32767).clip(-32768, 32767).astype(np.int16).tobytes()


def silence(seconds: float) -> bytes:
    return bytes(int(seconds * SR) * 2)


def chunked(stream: str, pcm: bytes, t0: float, size_s: float = 0.1) -> list[AudioChunk]:
    step = int(size_s * SR) * 2
    return [AudioChunk(stream, pcm[i : i + step], t0 + i / 2 / SR) for i in range(0, len(pcm), step)]  # type: ignore[arg-type]


class FakeAudio:
    def __init__(self, chunks: list[AudioChunk]):
        self._chunks = list(chunks)
        self.started = self.stopped = False

    def start(self):
        self.started = True

    def read(self, timeout=1.0):
        if self._chunks:
            return self._chunks.pop(0)
        time.sleep(0.01)
        return None

    def stop(self):
        self.stopped = True


class FakeSTT:
    """In-process stand-in for SubprocessSTT. hold=True never answers (to test cancelling the drain)."""

    def __init__(self, hold: bool = False):
        self._hold = hold
        self._out: queue.Queue = queue.Queue()
        self._closing = False
        self.closed = False
        self.jobs: list[tuple] = []

    def start(self):
        self._out.put(("ready",))

    def submit(self, seq, stream, t_start, pcm):
        self.jobs.append((seq, stream, t_start))
        if not self._hold:
            self._out.put(("done", seq, stream, t_start, [(0.0, len(pcm) / 32000, f"words from {stream} {seq}")],
                           len(pcm) / 32000 * 0.5, len(pcm) / 32000))  # pretend RTF 0.5

    def get(self, timeout=0.5):
        try:
            return self._out.get(timeout=min(timeout, 0.05))
        except queue.Empty:
            if self._closing and not self._hold:
                self._closing = False
                return ("closed",)
            return None

    def stop_input(self):
        self._closing = True

    def alive(self):
        return True

    def close(self, timeout=5.0):
        self.closed = True


class _Engine:
    def transcribe(self, pcm, sample_rate=16000):
        return [Utterance(0.0, len(pcm) / 32000, f"heard {len(pcm)} bytes")]

    def close(self):
        pass


def build():
    return _Engine()


def broken():
    raise RuntimeError("no model here")


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class StopEvent(threading.Event):
    pass


class ClockAudio:
    """Wall-clock fake for the A/B bleed check: remote audio starts at `play_after` seconds.
    With bleed=True the mic then also gets louder (the headphones leak into it)."""

    def __init__(self, play_after: float, bleed: bool):
        self.play_after, self.bleed = play_after, bleed
        self._pending: list[AudioChunk] = []
        self.t0 = 0.0

    def start(self):
        self.t0 = time.monotonic()

    def read(self, timeout=1.0):
        if not self._pending:
            time.sleep(0.1)
            t = time.monotonic() - self.t0 - 0.1
            playing = t >= self.play_after
            remote = noise(0.1, 0.1) if playing else silence(0.1)
            mic = np.frombuffer(noise(0.1, 0.003), dtype=np.int16).astype(np.int32)
            if playing and self.bleed:
                mic = mic + np.frombuffer(noise(0.1, 0.03), dtype=np.int16)
            self._pending = [AudioChunk("remote", remote, t), AudioChunk("you", mic.astype(np.int16).tobytes(), t)]  # type: ignore[arg-type]
        return self._pending.pop(0)

    def stop(self):
        pass
