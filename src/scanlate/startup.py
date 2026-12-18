"""Открытие браузера после фактической готовности локального backend'а."""

from __future__ import annotations

import http.client
import logging
import threading
import time
import webbrowser

logger = logging.getLogger(__name__)


def _backend_is_ready(host: str, port: int) -> bool:
    connection = http.client.HTTPConnection(host, port, timeout=1.0)
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        response.read()
        return response.status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def open_browser_when_ready(
    url: str,
    *,
    host: str,
    port: int,
    poll_interval: float = 0.2,
) -> threading.Thread:
    """Запускает фоновый поток, который откроет вкладку после ответа backend'а."""
    connect_host = "127.0.0.1" if host in {"0.0.0.0", ""} else host
    if connect_host == "::":
        connect_host = "::1"

    def worker() -> None:
        while not _backend_is_ready(connect_host, port):
            time.sleep(poll_interval)
        logger.info("Backend готов, открываю браузер: %s", url)
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            logger.exception("Не удалось открыть браузер")

    thread = threading.Thread(target=worker, name="open-browser-when-ready", daemon=True)
    thread.start()
    return thread
