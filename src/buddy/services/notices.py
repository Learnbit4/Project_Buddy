from __future__ import annotations

from urllib.parse import urlparse

from buddy.core.config import Settings

_LOCAL = ("localhost", "127.0.0.1", "::1")


def analysis_privacy_notice(cfg: Settings) -> list[str]:
    """Plain-language lines about where transcript text goes when it is analyzed. Empty when it stays local."""
    host = urlparse(cfg.llm_base_url).hostname or ""
    if host in _LOCAL:
        return []
    lines = [f"the text is sent to {host} for analysis."]
    if host.endswith("googleapis.com"):
        lines.append("On Google's free tier, Google may use this text and have humans review it "
                     "(ai.google.dev/gemini-api/terms). Do not analyze confidential meetings on a free-tier key.")
    return lines


RECORDING_CONSENT_LOCAL = (
    "Before you start: everyone on the call must know it is being recorded and transcribed.\n"
    "Kenya's Data Protection Act applies to personal data in the recording. Audio stays in RAM and is never saved;\n"
    "the transcript is saved locally and only leaves this laptop if you later analyze it with a cloud model."
)
RECORDING_CONSENT_CLOUD = (
    "Before you start: everyone on the call must know it is being recorded and transcribed.\n"
    "Kenya's Data Protection Act applies to personal data in the recording.\n"
    "CLOUD TRANSCRIPTION IS ON: the call audio is sent to {host} to be transcribed. Buddy never saves audio to disk,\n"
    "but the provider receives it. The transcript is saved locally; analysis later sends its text to your LLM provider."
)


def recording_consent(cfg: Settings) -> str:
    """The consent reminder shown before any recording, by the terminal and the web UI alike."""
    if cfg.stt_provider == "local":
        return RECORDING_CONSENT_LOCAL
    return RECORDING_CONSENT_CLOUD.format(host=urlparse(cfg.stt_base_url).hostname or cfg.stt_provider)
