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
