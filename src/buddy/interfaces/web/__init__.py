from __future__ import annotations

import secrets
import threading
import webbrowser

from buddy.core.config import Settings
from buddy.core.errors import ConfigError

DEFAULT_PORT = 8765


def serve(cfg: Settings, port: int = DEFAULT_PORT, open_browser: bool = True) -> None:
    """Run the local dashboard until Ctrl-C. Listens on 127.0.0.1 only."""
    try:
        import uvicorn

        from buddy.interfaces.web.app import create_app
    except ImportError as exc:
        raise ConfigError('The web UI needs FastAPI and uvicorn: python -m pip install -e ".[web]"') from exc
    token = secrets.token_urlsafe(24)
    url = f"http://127.0.0.1:{port}/?token={token}"
    print(f"Dashboard: {url}\nOnly this laptop can reach it. Press Ctrl-C to stop.")
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(create_app(cfg, token, port=port), host="127.0.0.1", port=port, log_level="warning")
