from __future__ import annotations

import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from playwright.sync_api import BrowserContext, sync_playwright

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def browser_executable_path() -> str:
    """Путь к Chromium, которым пользуется Playwright."""
    with sync_playwright() as playwright:
        return playwright.chromium.executable_path


def visible_browser_command(profile_dir: str, url: str, width: int = 1280, height: int = 900) -> list[str]:
    """Команда обычного видимого Chromium без подключения Playwright/CDP.

    Для ручного входа это важно: reCAPTCHA Magazine Pocket оценивает
    автоматизированный браузер слишком низко и возвращает ошибку 1202.
    """
    return [
        browser_executable_path(),
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--no-sandbox",
        "--disable-background-mode",
        f"--window-size={width},{height}",
        url,
    ]


_TRANSIENT_NAVIGATION_ERRORS = (
    "ERR_NETWORK_CHANGED",
    "ERR_CONNECTION_CLOSED",
    "ERR_CONNECTION_RESET",
    "ERR_CONNECTION_REFUSED",
    "ERR_CONNECTION_TIMED_OUT",
    "ERR_TIMED_OUT",
    "ERR_INTERNET_DISCONNECTED",
    "ERR_NAME_NOT_RESOLVED",
    "ERR_NAME_RESOLUTION_FAILED",
    "ERR_NETWORK_IO_SUSPENDED",
    "ERR_HTTP2_PROTOCOL_ERROR",
    "ERR_QUIC_PROTOCOL_ERROR",
    "ERR_EMPTY_RESPONSE",
    "ERR_SOCKET_NOT_CONNECTED",
    "NS_ERROR_NET_INTERRUPTED",
    "Timeout",
)


def is_transient_navigation_error(exc: BaseException) -> bool:
    """Сетевые сбои Chromium (переключение сети, обрыв соединения), которые проходят при повторе."""
    text = str(exc)
    return any(marker in text for marker in _TRANSIENT_NAVIGATION_ERRORS)


def goto_with_retry(
    page: Any,
    url: str,
    *,
    wait_until: str = "domcontentloaded",
    timeout: int = 45_000,
    attempts: int = 4,
    delay: float = 2.0,
    on_retry: Callable[[int, BaseException], None] | None = None,
) -> Any:
    """Открывает страницу, повторяя переход при временных сетевых ошибках.

    Chromium может вернуть ERR_NETWORK_CHANGED/ERR_CONNECTION_CLOSED при
    переключении сети или обрыве соединения CloudFront. Такие сбои обычно
    исчезают через несколько секунд, поэтому не стоит сразу валить скачивание.
    """
    last_error: BaseException | None = None
    for attempt in range(1, attempts + 1):
        try:
            return page.goto(url, wait_until=wait_until, timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - проверяем тип ошибки ниже
            last_error = exc
            if attempt >= attempts or not is_transient_navigation_error(exc):
                raise
            if on_retry is not None:
                on_retry(attempt, exc)
            wait_ms = int(delay * 1000 * attempt)
            try:
                page.wait_for_timeout(wait_ms)
            except Exception:  # noqa: BLE001 - страница могла закрыться
                time.sleep(wait_ms / 1000)
    if last_error is not None:
        raise last_error
    raise RuntimeError("Не удалось открыть страницу")


@contextmanager
def open_browser(
    profile_dir: str,
    headless: bool = True,
    viewport: dict[str, int] | None = None,
) -> Iterator[BrowserContext]:
    """Открывает постоянный профиль Chromium. Замок профиля держит вызывающий код."""
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=profile_dir,
            headless=headless,
            locale="ja-JP",
            timezone_id="Asia/Tokyo",
            viewport=viewport or {"width": 1280, "height": 900},
            user_agent=USER_AGENT,
            args=["--disable-blink-features=AutomationControlled", "--no-first-run"],
        )
        try:
            yield context
        finally:
            try:
                context.close()
            except Exception:
                pass
