import io
import wave
from types import SimpleNamespace

import pytest
from fakes_audio import FakeAudio, FakeSTT, noise

from buddy.adapters.registry import build_stt, check_stt_config
from buddy.adapters.stt.groq_cloud import GroqCloudSTT
from buddy.core.config import Settings
from buddy.core.errors import ConfigError, ProviderError
from buddy.interfaces import cli
from buddy.services.meeting import MeetingSession
from buddy.services.stt_worker import SubprocessSTT


class FakeClient:
    """Stands in for openai.OpenAI: records the request, returns a verbose_json-shaped reply."""

    def __init__(self, segments=None, text="", error=None):
        self.calls = []
        self._reply = SimpleNamespace(segments=segments, text=text)
        self._error = error
        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        if self._error:
            raise self._error
        return self._reply


def seg(text, start=0.0, end=2.0, **kw):
    return SimpleNamespace(text=text, start=start, end=end, **kw)


def engine(client, language=None, allowed="en,sw"):
    return GroqCloudSTT("k", "https://api.groq.com/openai/v1", "whisper-large-v3-turbo", language, allowed, client=client)


def test_request_is_a_valid_wav_with_segment_timestamps_and_no_language_by_default():
    c = FakeClient([seg("Habari yako, we start now.", 0.0, 3.0)])
    out = engine(c).transcribe(noise(2.0))
    assert [(u.start, u.end, u.text) for u in out] == [(0.0, 3.0, "Habari yako, we start now.")]
    kw = c.calls[0]
    assert kw["model"] == "whisper-large-v3-turbo" and kw["response_format"] == "verbose_json"
    assert kw["timestamp_granularities"] == ["segment"] and "language" not in kw
    name, data = kw["file"]
    with wave.open(io.BytesIO(data)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 16000, 32000)
    engine(c, language="en").transcribe(noise(1.0))
    assert c.calls[1]["language"] == "en"


def test_hallucinated_loops_and_non_speech_are_dropped_using_whispers_own_scores():
    c = FakeClient([
        seg("real words here", compression_ratio=1.4, no_speech_prob=0.05, avg_logprob=-0.3),
        seg("set it set it set it set it", compression_ratio=3.1, no_speech_prob=0.1, avg_logprob=-0.4),
        seg("thank you", compression_ratio=1.0, no_speech_prob=0.9, avg_logprob=-1.6),
        seg("quiet but real", compression_ratio=1.2, no_speech_prob=0.7, avg_logprob=-0.4),  # unsure, but confident text
        seg("   "),
    ])
    assert [u.text for u in engine(c).transcribe(noise(2.0))] == ["real words here", "quiet but real"]


def test_dict_segments_and_text_only_replies_work_and_tiny_clips_skip_the_request():
    c = FakeClient([{"text": " hello ", "start": 1.0, "end": 2.0}])
    assert [(u.start, u.text) for u in engine(c).transcribe(noise(2.0))] == [(1.0, "hello")]
    c2 = FakeClient(None, text="only text")
    assert engine(c2).transcribe(noise(2.0))[0].text == "only text"
    c3 = FakeClient([])
    assert engine(c3).transcribe(b"\x00\x00" * 100) == [] and c3.calls == []


def test_sdk_errors_become_provider_errors():
    with pytest.raises(ProviderError, match="Cloud transcription failed: 429"):
        engine(FakeClient(error=RuntimeError("429 rate limited"))).transcribe(noise(2.0))


def test_registry_requires_a_key_and_defaults_stay_local_and_private():
    assert Settings(_env_file=None).stt_provider == "local"
    with pytest.raises(ConfigError, match="BUDDY_STT_API_KEY"):
        check_stt_config(Settings(_env_file=None, stt_provider="groq"))
    with pytest.raises(ConfigError, match="deepgram"):
        check_stt_config(Settings(_env_file=None, stt_provider="deepgram"))
    check_stt_config(Settings(_env_file=None))  # local needs nothing
    eng = build_stt(Settings(_env_file=None, stt_provider="groq", stt_api_key="k"))
    assert isinstance(eng, GroqCloudSTT)


def test_meeting_refuses_to_start_cloud_stt_without_a_key_and_frees_the_slot(tmp_path):
    cfg = Settings(_env_file=None, data_dir=tmp_path / "d", stt_provider="groq")
    audio = FakeAudio([])
    with pytest.raises(ConfigError):
        MeetingSession(cfg, audio=audio).start()
    assert not audio.started and not (tmp_path / "d").exists()  # nothing was opened or created
    m = MeetingSession(Settings(_env_file=None, data_dir=tmp_path / "d"), audio=FakeAudio([]), stt=FakeSTT())
    m.start()
    m.stop()


def test_cloud_settings_reach_the_worker_process():
    f = SubprocessSTT.fields_from(Settings(_env_file=None, stt_provider="groq", stt_api_key="secret", stt_language="en"))
    assert f["stt_provider"] == "groq" and f["stt_api_key"] == "secret" and f["stt_language"] == "en"


def test_consent_text_names_the_cloud_host_only_when_audio_leaves(monkeypatch):
    monkeypatch.setattr(cli, "load_settings", lambda: Settings(_env_file=None))
    assert "never saved" in cli.consent_text() and "CLOUD" not in cli.consent_text()
    monkeypatch.setattr(cli, "load_settings", lambda: Settings(_env_file=None, stt_provider="groq", stt_api_key="k"))
    text = cli.consent_text()
    assert "CLOUD TRANSCRIPTION IS ON" in text and "api.groq.com" in text


def lang_client(language, text="Je suis tres heureux. Merci."):
    c = FakeClient([seg(text)])
    c._reply.language = language
    return c


def test_clips_detected_as_other_languages_are_dropped_but_english_and_swahili_stay():
    assert engine(lang_client("french")).transcribe(noise(2.0)) == []
    assert engine(lang_client("fr")).transcribe(noise(2.0)) == []
    assert engine(lang_client("russian")).transcribe(noise(2.0)) == []
    for lang in ("english", "English", "en", "swahili", "sw"):
        assert len(engine(lang_client(lang, "Habari za asubuhi, let us begin.")).transcribe(noise(2.0))) == 1, lang
    assert len(engine(lang_client(None, "No language reported.")).transcribe(noise(2.0))) == 1  # cannot judge: keep


def test_non_latin_text_is_dropped_even_without_a_language_field():
    c = FakeClient([seg("Кариб."), seg("Real English words.")])
    assert [u.text for u in engine(c).transcribe(noise(2.0))] == ["Real English words."]


def test_filter_is_off_when_the_language_is_forced_or_the_list_is_empty():
    assert len(engine(lang_client("french"), language="fr").transcribe(noise(2.0))) == 1
    assert len(engine(lang_client("french"), allowed="").transcribe(noise(2.0))) == 1
    assert len(engine(lang_client("russian", "Привет"), allowed="en,ru").transcribe(noise(2.0))) == 1  # opted in
