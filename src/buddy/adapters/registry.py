from __future__ import annotations

from buddy.core.config import Settings
from buddy.core.errors import ConfigError
from buddy.core.ports import AudioDevice, AudioSource, LLMClient, STTEngine


def build_stt(cfg: Settings) -> STTEngine:
    if cfg.stt_provider == "local":
        from buddy.adapters.stt.faster_whisper_local import FasterWhisperSTT

        return FasterWhisperSTT(cfg.stt_model, cfg.stt_compute_type, cfg.stt_cpu_threads)
    if cfg.stt_provider == "groq":
        check_stt_config(cfg)
        from buddy.adapters.stt.groq_cloud import GroqCloudSTT

        return GroqCloudSTT(cfg.stt_api_key, cfg.stt_base_url, cfg.stt_cloud_model, cfg.stt_language,
                             cfg.stt_allowed_languages)
    raise ConfigError(f"STT provider {cfg.stt_provider!r} is not implemented yet")


def check_stt_config(cfg: Settings) -> None:
    """Fail in the parent process, before capture starts, if the chosen STT cannot work."""
    if cfg.stt_provider == "deepgram":
        raise ConfigError("STT provider 'deepgram' is not implemented yet. Use 'local' or 'groq'.")
    if cfg.stt_provider == "groq" and not cfg.stt_api_key:
        raise ConfigError("BUDDY_STT_PROVIDER=groq needs BUDDY_STT_API_KEY in .env (free key: console.groq.com/keys).")


def build_llm(cfg: Settings) -> LLMClient:
    from buddy.adapters.llm.openai_compat import OpenAICompatLLM

    return OpenAICompatLLM(cfg.llm_base_url, cfg.llm_api_key, cfg.llm_model, cfg.llm_timeout_s)


def build_audio(cfg: Settings) -> AudioSource:
    from buddy.adapters.audio.wasapi import WasapiSource

    return WasapiSource(cfg.loopback_device_id, cfg.mic_device_id)


def list_audio_devices() -> list[AudioDevice]:
    from buddy.adapters.audio.wasapi import list_devices

    return list_devices()
