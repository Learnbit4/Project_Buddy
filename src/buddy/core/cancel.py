from __future__ import annotations

import threading

from buddy.core.errors import Cancelled


class CancelToken:
    """Passed into long operations; they call check() between units of work."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise Cancelled("operation cancelled")
