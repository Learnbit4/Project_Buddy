import json
import sys
import threading
import types

import numpy as np
import pytest
from fakes_audio import ClockAudio, FakeAudio, FakeSTT, chunked, noise, silence, wait_for

from buddy.adapters.audio.convert import rms_db, to_mono_16k
from buddy.core.cancel import CancelToken
from buddy.core.config import Settings
from buddy.core.errors import AudioError, Cancelled, SessionBusy
from buddy.core.events import SegmentAdded
from buddy.ingestion.live.bleed import analyze_bleed, assemble_timeline
from buddy.services import stt_worker
from buddy.ingestion.live.segmenter import VadConfig, VadSegmenter
from buddy.services.meeting import MeetingSession, format_timestamp
from buddy.services.stt_worker import SubprocessSTT

SR = 16000


# ---- convert
def test_to_mono_16k_stereo_48k_keeps_pitch_and_length():
    t = np.arange(4800) / 48000
    s = (np.sin(2 * np.pi * 440 * t) * 12000).astype(np.int16)
    out = np.frombuffer(to_mono_16k(np.column_stack([s, s]).tobytes(), 2, 48000), dtype=np.int16)
    assert len(out) == 1600
    peak = np.argmax(np.abs(np.fft.rfft(out))) * SR / len(out)
    assert abs(peak - 440) < 15


def test_to_mono_16k_44100_and_passthrough():
    raw = (np.random.default_rng(0).normal(0, 3000, 4410)).astype(np.int16).tobytes()
    assert len(to_mono_16k(raw, 1, 44100)) // 2 == 1600
    assert to_mono_16k(raw, 1, 16000) == raw
    assert to_mono_16k(b"", 2, 48000) == b""
    assert rms_db(bytes(100)) == -90.0 and rms_db(raw) > -40


# ---- segmenter
def run_vad(sig: bytes, step_s=0.1, t0=0.0, cfg=None):
    seg, out = VadSegmenter(cfg or VadConfig(min_segment_s=0.0)), []
    step = int(step_s * SR) * 2
    for i in range(0, len(sig), step):
        out += seg.feed(sig[i : i + step], t0 + i / 2 / SR)
    return seg, out + seg.flush()


def test_segmenter_cuts_on_silence_and_pads():
    sig = silence(1) + noise(2) + silence(1.5) + noise(2) + silence(1)
    _, out = run_vad(sig)
    assert len(out) == 2
    assert 0.7 < out[0].t_start < 1.0 and 4.2 < out[1].t_start < 4.6
    assert all(2.0 < len(s.pcm) / 32000 < 2.6 for s in out)


def test_segmenter_drops_blips_and_caps_length_at_a_dip():
    _, out = run_vad(silence(1) + noise(0.1) + silence(2))
    assert out == []
    dip = noise(13.5) + silence(0.2) + noise(30)  # continuous speech, one tiny pause just before the 15 s cap
    _, out = run_vad(silence(0.5) + dip + silence(1), cfg=VadConfig(min_segment_s=0.0, max_segment_s=15.0))
    assert len(out) >= 3 and all(len(s.pcm) / 32000 <= 15.5 for s in out)
    assert abs((out[0].t_start + len(out[0].pcm) / 32000) - 14.2) < 0.5  # first cut lands on the dip


def test_segmenter_gap_and_tick_close_open_segments():
    seg = VadSegmenter(VadConfig(min_segment_s=0.0))
    got = seg.feed(noise(1.0), 0.0)
    assert got == [] and seg.in_speech
    assert seg.tick(0.2) == []  # not idle long enough
    assert len(seg.tick(1.0)) == 1 and not seg.in_speech
    seg.feed(noise(1.0), 10.0)
    out = seg.feed(noise(1.0), 20.0)  # timestamp jump: previous speech closes first
    assert len(out) == 1 and abs(out[0].t_start - 10.0) < 0.3


# ---- bleed
def test_bleed_detects_leak_and_clean_mic():
    rng = np.random.default_rng(3)
    env = np.repeat(rng.uniform(0.02, 0.6, 80), 1600)  # 8 s of speech-like bursts
    remote = (rng.normal(0, 1, len(env)) * env * 20000).astype(np.int16)
    mic_clean = (rng.normal(0, 1, len(env)) * 100).astype(np.int16)
    leak = np.roll(remote, 800) // 4 + mic_clean
    assert analyze_bleed(remote, leak).verdict == "bleed"
    assert analyze_bleed(remote, mic_clean).verdict == "ok"
    assert analyze_bleed(np.zeros(len(env), np.int16), mic_clean).verdict == "no_remote_audio"
    assert analyze_bleed(remote, np.zeros(len(env), np.int16)).verdict == "mic_silent"


def test_assemble_timeline_places_chunks_and_leaves_gaps():
    x = assemble_timeline([(1.0, noise(0.5)), (99.0, noise(0.5))], 3.0)
    assert len(x) == 3 * SR and not x[:SR].any() and x[SR : SR + 8000].any() and not x[2 * SR :].any()


# ---- MeetingSession
def cfg(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path / "data", min_segment_s=0.0)


def scripted_audio():
    c = (chunked("remote", silence(2) + noise(2) + silence(1.2), 0.0)
         + chunked("you", silence(5) + noise(1.5) + silence(1.2), 0.0))
    return FakeAudio(sorted(c, key=lambda ch: ch.t_start))


def test_meeting_end_to_end(tmp_path):
    audio, stt = scripted_audio(), FakeSTT()
    m = MeetingSession(cfg(tmp_path), title="Standup", audio=audio, stt=stt)
    events = []
    m.subscribe(events.append)
    sid = m.start()
    assert wait_for(lambda: m.stats().segments == 2)
    m.stop()
    d = tmp_path / "data" / "sessions" / sid
    lines = [json.loads(x) for x in (d / "transcript.jsonl").read_text(encoding="utf-8").splitlines()]
    assert sorted(x["speaker_or_section"] for x in lines) == ["Remote", "You"]
    assert all(x["timestamp"].startswith("00:00:") for x in lines)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "stopped" and meta["source_type"] == "live_meeting" and meta["segments"] == 2
    assert audio.started and audio.stopped and stt.closed
    assert sum(isinstance(e, SegmentAdded) for e in events) == 2


def test_meeting_flushes_speech_still_open_at_stop(tmp_path):
    audio = FakeAudio(chunked("remote", silence(1) + noise(2), 0.0))  # ends mid-speech
    m = MeetingSession(cfg(tmp_path), audio=audio, stt=FakeSTT())
    m.start()
    assert wait_for(lambda: not audio._chunks)
    m.stop()
    assert m.stats().segments == 1 and m.stats().state == "stopped"


def test_only_one_active_session_and_stop_is_idempotent(tmp_path):
    a = MeetingSession(cfg(tmp_path), audio=FakeAudio([]), stt=FakeSTT())
    a.start()
    with pytest.raises(SessionBusy):
        MeetingSession(cfg(tmp_path), audio=FakeAudio([]), stt=FakeSTT()).start()
    a.stop()
    a.stop()
    b = MeetingSession(cfg(tmp_path), audio=FakeAudio([]), stt=FakeSTT())
    b.start()
    b.stop()


def test_cancelling_the_drain_marks_session_cancelled(tmp_path):
    audio = FakeAudio(chunked("remote", silence(1) + noise(2) + silence(1.2), 0.0))
    m = MeetingSession(cfg(tmp_path), audio=audio, stt=FakeSTT(hold=True))
    sid = m.start()
    assert wait_for(lambda: m.stats().pending == 1)
    tok = CancelToken()
    threading.Timer(0.3, tok.cancel).start()
    with pytest.raises(Cancelled):
        m.stop(tok)
    meta = json.loads((tmp_path / "data" / "sessions" / sid / "meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "cancelled" and meta["dropped_segments"] == 1


def test_start_failure_releases_the_session_slot(tmp_path):
    class BadAudio(FakeAudio):
        def start(self):
            raise AudioError("no device")

    with pytest.raises(AudioError):
        MeetingSession(cfg(tmp_path), audio=BadAudio([]), stt=FakeSTT()).start()
    m = MeetingSession(cfg(tmp_path), audio=FakeAudio([]), stt=FakeSTT())
    m.start()
    m.stop()


def test_format_timestamp():
    assert format_timestamp(75.9) == "00:01:15" and format_timestamp(3725) == "01:02:05"


# ---- real subprocess (spawn) with a fake engine
def collect(stt, kinds, timeout=60):
    seen = []
    assert wait_for(lambda: (m := stt.get(0.2)) is not None and not seen.append(m) and any(x[0] in kinds for x in seen), timeout)
    return seen


def test_subprocess_stt_roundtrip():
    stt = SubprocessSTT({}, engine_spec="fakes_audio:build")
    stt.start()
    try:
        stt.submit(1, "remote", 3.0, bytes(6400))
        stt.stop_input()
        seen = collect(stt, {"closed"})
        kinds = [x[0] for x in seen]
        assert kinds == ["ready", "done", "closed"]
        assert seen[1][1:4] == (1, "remote", 3.0) and seen[1][4][0][2] == "heard 6400 bytes"
    finally:
        stt.close()
    assert not stt.alive()


def test_subprocess_stt_reports_model_load_failure():
    stt = SubprocessSTT({}, engine_spec="fakes_audio:broken")
    stt.start()
    try:
        seen = collect(stt, {"fatal"})
        assert "no model here" in seen[-1][1]
    finally:
        stt.close()


# ---- WASAPI adapter against a fake pyaudiowpatch (checks our logic, not the real driver)
def fake_pyaudio(monkeypatch):
    devices = [
        dict(index=0, name="Speakers (Realtek)", hostApi=0, maxInputChannels=0, defaultSampleRate=48000.0, isLoopbackDevice=False),
        dict(index=1, name="Speakers (Realtek) [Loopback]", hostApi=0, maxInputChannels=2, defaultSampleRate=48000.0, isLoopbackDevice=True),
        dict(index=2, name="Mic (Realtek)", hostApi=0, maxInputChannels=1, defaultSampleRate=44100.0, isLoopbackDevice=False),
        dict(index=3, name="Other API mic", hostApi=1, maxInputChannels=1, defaultSampleRate=44100.0, isLoopbackDevice=False),
    ]
    opened = []

    class PA:
        def get_host_api_info_by_type(self, t):
            return {"index": 0, "defaultOutputDevice": 0, "defaultInputDevice": 2}

        def get_device_count(self):
            return len(devices)

        def get_device_info_by_index(self, i):
            return devices[i]

        def get_loopback_device_info_generator(self):
            return (d for d in devices if d["isLoopbackDevice"])

        def open(self, **kw):
            opened.append(kw)
            return types.SimpleNamespace(stop_stream=lambda: None, close=lambda: None)

        def terminate(self):
            pass

    mod = types.SimpleNamespace(PyAudio=PA, paWASAPI=13, paInt16=8, paContinue=0)
    monkeypatch.setitem(sys.modules, "pyaudiowpatch", mod)
    return opened


def test_wasapi_lists_devices_and_flags_defaults(monkeypatch):
    fake_pyaudio(monkeypatch)
    from buddy.adapters.audio.wasapi import list_devices

    devs = list_devices()
    assert [(d.index, d.kind, d.is_default) for d in devs] == [(1, "loopback", True), (2, "input", True)]


def test_wasapi_source_converts_and_labels_streams(monkeypatch):
    opened = fake_pyaudio(monkeypatch)
    from buddy.adapters.audio.wasapi import WasapiSource

    src = WasapiSource()
    src.start()
    assert [o["input_device_index"] for o in opened] == [1, 2]
    opened[0]["stream_callback"](np.zeros(4800 * 2, np.int16).tobytes(), 4800, {}, 0)
    opened[1]["stream_callback"](np.zeros(4410, np.int16).tobytes(), 4410, {}, 0)
    got = {c.stream: c for c in (src.read(1), src.read(1))}
    assert set(got) == {"remote", "you"} and all(len(c.pcm) == 3200 for c in got.values())
    assert src.read(0.05) is None
    src.stop()


def test_wasapi_rejects_non_loopback_id_and_missing_driver(monkeypatch):
    fake_pyaudio(monkeypatch)
    from buddy.adapters.audio.wasapi import WasapiSource

    with pytest.raises(AudioError, match="not a loopback"):
        WasapiSource(loopback_device_id=2).start()
    monkeypatch.setitem(sys.modules, "pyaudiowpatch", None)
    with pytest.raises(AudioError, match="PyAudioWPatch"):
        WasapiSource().start()


# ---- A/B bleed rule, loud-mic rule, and the phased service
def test_bleed_ab_level_rise_catches_leak_even_without_envelope_match():
    rng = np.random.default_rng(5)
    remote = (rng.normal(0, 1, 8 * SR) * 3000).astype(np.int16)
    quiet = lambda n: (rng.normal(0, 1, n) * 100).astype(np.int16)  # about -50 dBFS
    loud_unrelated = (rng.normal(0, 1, 8 * SR) * 2000).astype(np.int16)  # about -24 dBFS, uncorrelated
    r = analyze_bleed(remote, loud_unrelated, quiet(5 * SR))
    assert r.verdict == "bleed" and r.rise_db > 20 and r.baseline_db < -45
    assert analyze_bleed(remote, quiet(8 * SR), quiet(5 * SR)).verdict in ("ok", "possible_bleed")


def test_loud_mic_without_baseline_is_not_called_ok():
    rng = np.random.default_rng(6)
    remote = (rng.normal(0, 1, 8 * SR) * 3000).astype(np.int16)
    loud = (rng.normal(0, 1, 8 * SR) * 2500).astype(np.int16)
    assert analyze_bleed(remote, loud).verdict == "mic_loud"


def test_check_bleed_service_runs_both_phases():
    from buddy.services.audio_check import check_bleed

    kw = dict(baseline_seconds=0.6, ready_seconds=0.2)
    seen = []
    leak = check_bleed(Settings(_env_file=None), 1.0, seen.append, audio=ClockAudio(0.8, bleed=True), **kw)
    assert leak.verdict == "bleed" and leak.rise_db > 10
    assert len({p.message for p in seen}) == 3  # baseline, ready, play
    clean = check_bleed(Settings(_env_file=None), 1.0, audio=ClockAudio(0.8, bleed=False), **kw)
    assert clean.verdict != "bleed" and abs(clean.rise_db) < 3


# ---- the child must survive Ctrl-C (Windows sends it to every process on the console)
def test_worker_ignores_interrupts(monkeypatch):
    import signal

    calls = []
    monkeypatch.setattr(stt_worker.signal, "signal", lambda sig, handler: calls.append((sig, handler)))
    stt_worker._ignore_interrupts()
    assert (signal.SIGINT, signal.SIG_IGN) in calls


def test_worker_fields_include_priority_toggle():
    cfg = Settings(_env_file=None, stt_low_priority=False)
    assert SubprocessSTT.fields_from(cfg)["stt_low_priority"] is False
    assert Settings(_env_file=None).stt_low_priority is True


# ---- lag and speed reporting
def test_meeting_reports_stt_speed_in_stats_and_meta(tmp_path):
    audio = FakeAudio(chunked("remote", silence(1) + noise(2) + silence(1.2), 0.0))
    m = MeetingSession(cfg(tmp_path), audio=audio, stt=FakeSTT())
    sid = m.start()
    assert wait_for(lambda: m.stats().segments == 1)
    m.stop()
    st = m.stats()
    assert st.lag_s == 0 and abs(st.stt_rtf - 0.5) < 0.01
    meta = json.loads((tmp_path / "data" / "sessions" / sid / "meta.json").read_text(encoding="utf-8"))
    assert meta["stt_rtf"] == 0.5 and meta["audio_s"] > 2


def test_meeting_lag_counts_queued_speech(tmp_path):
    audio = FakeAudio(chunked("remote", silence(1) + noise(2) + silence(1.2), 0.0))
    m = MeetingSession(cfg(tmp_path), audio=audio, stt=FakeSTT(hold=True))
    m.start()
    assert wait_for(lambda: m.stats().lag_s > 2.0)
    tok = CancelToken()
    tok.cancel()
    with pytest.raises(Cancelled):
        m.stop(tok)


def test_hot_mic_baseline_is_reported_as_noisy_mic():
    rng = np.random.default_rng(8)
    remote = (rng.normal(0, 1, 8 * SR) * 3000).astype(np.int16)
    hot = lambda n: (rng.normal(0, 1, n) * 900).astype(np.int16)  # about -31 dBFS even with nothing playing
    r = analyze_bleed(remote, hot(8 * SR), hot(5 * SR))
    assert r.verdict == "noisy_mic" and r.baseline_db > -35 and "Microphone Boost" in r.message


def test_envelope_match_alone_cannot_prove_bleed_when_a_baseline_exists(monkeypatch):
    from buddy.ingestion.live import bleed

    rng = np.random.default_rng(9)
    remote = (rng.normal(0, 1, 8 * SR) * 3000).astype(np.int16)
    quiet = lambda n: (rng.normal(0, 1, n) * 100).astype(np.int16)
    monkeypatch.setattr(bleed, "_correlation", lambda a, b: 0.9)
    assert analyze_bleed(remote, quiet(8 * SR), quiet(5 * SR)).verdict == "possible_bleed"
    assert analyze_bleed(remote, quiet(8 * SR)).verdict == "bleed"  # no baseline: the match is all we have


# ---- batching: Whisper pays for a full 30 s window per call, so short pauses must not cut short segments
def test_short_pauses_are_batched_into_one_long_segment_and_long_pauses_split():
    talk = noise(3) + silence(0.8) + noise(3) + silence(0.8) + noise(3) + silence(0.8) + noise(3)  # ~12.4 s
    default = VadConfig()
    _, batched = run_vad(silence(1) + talk + silence(1), cfg=default)
    _, eager = run_vad(silence(1) + talk + silence(1), cfg=VadConfig(min_segment_s=0.0))
    assert len(eager) == 4 and len(batched) == 2  # 4 Whisper calls become 2: one long, one remainder
    assert len(batched[0].pcm) / 32000 > 10 and len(eager[0].pcm) / 32000 < 4
    _, split = run_vad(noise(3) + silence(3.0) + noise(3) + silence(3.0), cfg=default)
    assert len(split) == 2  # a 3 s pause is a real pause: send what we have


def test_tick_waits_longer_for_short_segments():
    seg = VadSegmenter(VadConfig())
    seg.feed(noise(2.0), 0.0)
    assert seg.tick(1.0) == [] and len(seg.tick(2.8)) == 1
    seg2 = VadSegmenter(VadConfig())
    seg2.feed(noise(11.0), 0.0)  # long enough: the normal short silence closes it
    assert len(seg2.tick(0.8)) == 1


def test_default_settings_batch_speech():
    c = Settings(_env_file=None)
    assert c.min_segment_s == 10.0 and c.max_segment_s == 25.0 and c.vad_long_silence_ms == 2500
