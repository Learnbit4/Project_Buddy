from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000
_ENV_HOP = 160  # 10 ms
_MAX_LAG = 50  # +-0.5 s
BLEED_THRESHOLD = 0.45  # [guessing] envelope match; tune on real recordings
POSSIBLE_THRESHOLD = 0.25
RISE_BLEED_DB = 6.0  # mic got this much louder when remote audio played = it hears the headphones
RISE_POSSIBLE_DB = 3.0
NOISY_BASELINE_DB = -45.0  # mic noise floor above this (nothing playing, you silent) is too hot
LOUD_MIC_DB = -45.0  # without a baseline: a "silent" mic louder than this heard something


@dataclass(frozen=True)
class BleedReport:
    remote_db: float
    you_db: float
    correlation: float
    verdict: str  # ok | bleed | possible_bleed | noisy_mic | mic_loud | no_remote_audio | mic_silent
    message: str
    baseline_db: float | None = None  # mic level with nothing playing
    rise_db: float | None = None  # you_db - baseline_db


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


def _correlation(remote: np.ndarray, you: np.ndarray) -> float:
    a, b = _envelope(remote), _envelope(you)
    n = min(len(a), len(b))
    if n < 3:
        return 0.0
    a, b = a[:n] - a[:n].mean(), b[:n] - b[:n].mean()
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom <= 0:
        return 0.0
    full = np.correlate(a, b, mode="full")
    mid = n - 1
    return float(np.max(np.abs(full[max(0, mid - _MAX_LAG) : mid + _MAX_LAG + 1])) / denom)


def analyze_bleed(remote: np.ndarray, you: np.ndarray, baseline_you: np.ndarray | None = None) -> BleedReport:
    """Did the mic pick up what the headphones played?

    Strongest evidence is the A/B level rise: mic level with remote audio playing vs. with nothing playing.
    The envelope match is a second opinion. Both assume you stayed silent.
    """
    r_db, y_db = _db(remote), _db(you)
    base_db = _db(baseline_you) if baseline_you is not None and len(baseline_you) else None
    rise = None if base_db is None else y_db - max(base_db, -70.0)

    def report(verdict: str, message: str, corr: float = 0.0) -> BleedReport:
        return BleedReport(r_db, y_db, corr, verdict, message, base_db, rise)

    if r_db < -60:
        return report("no_remote_audio", "No remote audio was captured. Play speech through your headphones during "
                      "the test, and check the loopback device (buddy --list-devices).")
    if y_db < -75:
        return report("mic_silent", "The mic is silent: it is muted or the wrong device. This does not prove there "
                      "is no bleed. Check BUDDY_MIC_DEVICE_ID.")
    corr = _correlation(remote, you)
    # With a baseline, only a real level rise proves bleed: the envelope match alone gave 0.67 on a clean
    # synthetic mic, so it can only raise "possible". Without a baseline it is all we have.
    if (rise is not None and rise >= RISE_BLEED_DB) or (rise is None and corr >= BLEED_THRESHOLD):
        return report("bleed", "The mic is hearing the remote audio (it got louder when audio played). Use wired "
                      "headphones that seal, lower the volume, move the mic away from the earpieces, or use a "
                      "headset mic. Unless you spoke during the test.", corr)
    if base_db is not None and base_db > NOISY_BASELINE_DB:
        return report("noisy_mic", f"Your mic noise floor is {base_db:.0f} dBFS with nothing playing and you silent "
                      "(a quiet room is about -55 to -65). That is too hot: it drowns the bleed test, makes Whisper "
                      "hallucinate, and mixes room noise into 'You'. Lower the mic input level and Microphone Boost "
                      "in Windows Sound settings, then re-run until the baseline is below -45.", corr)
    if corr >= POSSIBLE_THRESHOLD or (rise is not None and rise >= RISE_POSSIBLE_DB):
        return report("possible_bleed", "Weak sign that the mic hears the remote audio. Re-run once; lower the "
                      "volume if it repeats.", corr)
    if baseline_you is None and y_db > LOUD_MIC_DB:
        return report("mic_loud", f"The mic was loud during a test where you stayed silent ({y_db:.0f} dBFS; a quiet "
                      "room is about -55 to -65). Either you made noise or it hears the headphones. Re-run with the "
                      "baseline phase (default) to tell them apart.", corr)
    return report("ok", "No sign that the mic hears the remote audio.", corr)
