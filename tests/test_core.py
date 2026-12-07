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


def test_device_ids_accept_numbers_blanks_and_a_pasted_list_devices_line():
    from buddy.core.config import Settings

    c = Settings(_env_file=None, loopback_device_id="10* Speakers (2- High Definition Audio Device) [Loopback]  [2 ch, 48000 Hz]",
                 mic_device_id="9")
    assert (c.loopback_device_id, c.mic_device_id) == (10, 9)
    assert Settings(_env_file=None, mic_device_id="  ").mic_device_id is None
    assert Settings(_env_file=None, mic_device_id=7).mic_device_id == 7


def test_bad_env_value_is_a_config_error_naming_the_variable_not_a_traceback(monkeypatch):
    import pytest

    from buddy.core.config import load_settings
    from buddy.core.errors import ConfigError

    monkeypatch.setenv("BUDDY_MIC_DEVICE_ID", "the microphone")
    with pytest.raises(ConfigError, match="BUDDY_MIC_DEVICE_ID"):
        load_settings(_env_file=None)
    monkeypatch.delenv("BUDDY_MIC_DEVICE_ID")
    monkeypatch.setenv("BUDDY_STT_PROVIDER", "nonsense")
    with pytest.raises(ConfigError, match="BUDDY_STT_PROVIDER"):
        load_settings(_env_file=None)
