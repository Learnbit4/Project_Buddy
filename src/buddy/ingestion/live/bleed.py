from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000
_ENV_HOP = 160  # 10 ms
_MAX_LAG = 50  # +-0.5 s
BLEED_THRESHOLD = 0.45  # [guessing] tune on real recordings
POSSIBLE_THRESHOLD = 0.25


@dataclass(frozen=True)
class BleedReport:
    remote_db: float
    you_db: float
    correlation: float
    verdict: str  # ok | bleed | possible_bleed | no_remote_audio | mic_silent
    message: str


def assemble_timeline(chunks: list[tuple[float, bytes]], seconds: float) -> np.ndarray:
    """Place (t_start, pcm) chunks on a common timeline; gaps stay zero (loopback sends nothing when silent)."""
    out = np.zeros(int(seconds * SAMPLE_RATE), dtype=np.int16)
    for t, pcm in chunks:
        x = np.frombuffer(pcm, dtype=np.int16)
        i = int(round(t * SAMPLE_RATE))
        if i < 0 or i >= len(out):
            continue
        n = min(len(x), len(out) - i)
        out[i : i + n] = x[:n]
    return out


def _db(x: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(np.square(x.astype(np.float32) / 32768.0)))) if len(x) else 0.0
    return max(-90.0, 20 * np.log10(rms)) if rms > 0 else -90.0


def _envelope(x: np.ndarray) -> np.ndarray:
    n = len(x) // _ENV_HOP
    frames = x[: n * _ENV_HOP].astype(np.float32).reshape(n, _ENV_HOP)
    return np.sqrt(np.mean(frames * frames, axis=1))


def analyze_bleed(remote: np.ndarray, you: np.ndarray) -> BleedReport:
    """Did the mic pick up what the speakers played? Run with the mic silent and audio playing."""
    r_db, y_db = _db(remote), _db(you)
    if r_db < -60:
        return BleedReport(r_db, y_db, 0.0, "no_remote_audio",
                           "No remote audio was captured. Play speech through your headphones during the test, "
                           "and check the loopback device (buddy --list-devices).")
    if y_db < -75:
        return BleedReport(r_db, y_db, 0.0, "mic_silent",
                           "The mic is silent: it is muted or the wrong device. This does not prove there is no bleed. "
                           "Check BUDDY_MIC_DEVICE_ID.")
    a, b = _envelope(remote), _envelope(you)
    n = min(len(a), len(b))
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    corr = 0.0
    if denom > 0:
        full = np.correlate(a, b, mode="full")
        mid = n - 1
        corr = float(np.max(np.abs(full[max(0, mid - _MAX_LAG) : mid + _MAX_LAG + 1])) / denom)
    if corr >= BLEED_THRESHOLD:
        return BleedReport(r_db, y_db, corr, "bleed",
                           "The mic is hearing the remote audio. Use wired headphones, lower the volume, "
                           "or move the mic away from the earpieces.")
    if corr >= POSSIBLE_THRESHOLD:
        return BleedReport(r_db, y_db, corr, "possible_bleed",
                           "Weak match between mic and remote audio. Re-run once; lower the volume if it repeats.")
    return BleedReport(r_db, y_db, corr, "ok", "No sign that the mic hears the remote audio.")
