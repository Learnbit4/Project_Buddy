class BuddyError(Exception):
    """Base class for all Buddy errors."""


class ConfigError(BuddyError):
    pass


class ProviderError(BuddyError):
    """An STT/LLM provider call failed."""


class SessionBusy(BuddyError):
    """A meeting session is already active."""


class Cancelled(BuddyError):
    pass


class IngestionError(BuddyError):
    """A source file could not be read into a Session."""


class NoTextLayerError(IngestionError):
    """A PDF has no extractable text (scanned/image-only). OCR is not supported."""


class AnalysisError(BuddyError):
    """Analysis could not produce a result."""


class ExportError(BuddyError):
    """Report rendering failed."""


class AudioError(BuddyError):
    """Audio capture failed (missing driver, bad device id, stream error)."""
