from __future__ import annotations

import time

from buddy.adapters.registry import build_audio, list_audio_devices
from buddy.core.cancel import CancelToken
from buddy.core.config import Settings
from buddy.core.events import Progress, ProgressCallback
from buddy.core.ports import AudioDevice, AudioSource
from buddy.ingestion.live.bleed import BleedReport, analyze_bleed, assemble_timeline


def list_devices() -> list[AudioDevice]:
    return list_audio_devices()


def check_bleed(
    cfg: Settings,
    seconds: float = 8.0,
    on_progress: ProgressCallback | None = None,
    cancel: CancelToken | None = None,
    *,
    audio: AudioSource | None = None,
    baseline_seconds: float = 5.0,
    ready_seconds: float = 4.0,
) -> BleedReport:
    """A/B test, RAM only. Phase 1: nothing playing (mic baseline). Phase 2: remote audio playing.
    If the mic gets louder in phase 2 while you stay silent, it is hearing the headphones."""
    audio = audio or build_audio(cfg)
    phases = [
        ("baseline", baseline_seconds, "PHASE 1/2: pause all audio and stay silent"),
        ("ready", ready_seconds, "Now start speech playing in your headphones (a video), at call volume"),
        ("play", seconds, "PHASE 2/2: keep it playing and stay silent"),
    ]
    recorded: dict[str, dict[str, list[tuple[float, bytes]]]] = {
        "baseline": {"remote": [], "you": []}, "play": {"remote": [], "you": []}}
    audio.start()
    try:
        t0 = time.monotonic()
        for name, duration, message in phases:
            phase_start = time.monotonic()
            offset = phase_start - t0
            while (elapsed := time.monotonic() - phase_start) < duration:
                if cancel:
                    cancel.check()
                if on_progress:
                    on_progress(Progress("bleed", int(elapsed), int(duration), message))
                chunk = audio.read(timeout=0.2)
                if chunk is not None and name in recorded:
                    recorded[name][chunk.stream].append((chunk.t_start - offset, chunk.pcm))
    finally:
        audio.stop()
    play, base = recorded["play"], recorded["baseline"]
    return analyze_bleed(
        assemble_timeline(play["remote"], seconds),
        assemble_timeline(play["you"], seconds),
        assemble_timeline(base["you"], baseline_seconds),
    )
