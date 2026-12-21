from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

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
