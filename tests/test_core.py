import pytest

from buddy.adapters.registry import build_stt
from buddy.core.cancel import CancelToken
from buddy.core.config import Settings
from buddy.core.errors import Cancelled, ConfigError
from buddy.core.schema import Segment, Session


def test_session_roundtrip():
    s = Session(source_type="document", title="t", segments=[Segment(timestamp="Page 1", speaker_or_section="Intro", text="hi")])
    again = Session.model_validate_json(s.model_dump_json())
    assert again == s and len(s.session_id) == 36


def test_cancel_token():
    tok = CancelToken()
    tok.check()
    tok.cancel()
    with pytest.raises(Cancelled):
        tok.check()


def test_settings_env(monkeypatch):
    monkeypatch.setenv("BUDDY_LLM_MODEL", "x")
    monkeypatch.setenv("BUDDY_MIC_DEVICE_ID", "7")
    cfg = Settings(_env_file=None)
    assert cfg.llm_model == "x" and cfg.mic_device_id == 7


def test_unimplemented_stt_provider():
    with pytest.raises(ConfigError):
        build_stt(Settings(_env_file=None, stt_provider="groq"))


def test_llm_timeout_defaults_differ_for_local_and_cloud():
    from buddy.adapters.llm.openai_compat import OpenAICompatLLM

    assert OpenAICompatLLM("http://localhost:11434/v1", "k", "m")._client.timeout == 1800.0
    assert OpenAICompatLLM("https://generativelanguage.googleapis.com/v1beta/openai/", "k", "m")._client.timeout == 120.0
    assert OpenAICompatLLM("https://x.example/v1", "k", "m", timeout_s=30)._client.timeout == 30
