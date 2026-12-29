from __future__ import annotations

import logging
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from .config import Config
from .db import Database
from .services.downloads import cleanup_temp_dirs
from .services.jobs import (
    claim_next_job,
    enqueue_check,
    execute_job,
    list_due_series,
    recover_interrupted_jobs,
)
from .models import utcnow
from .settings import get_settings
from .sources import AdapterContext
from .sources.browser import visible_browser_command

logger = logging.getLogger(__name__)


class BackgroundWorker:
    """Один фоновый поток: планировщик проверок и очередь задач (проверки + скачивание)."""

    def __init__(self, db: Database, config: Config):
        self.db = db
        self.config = config
        self.browser_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._login_thread: threading.Thread | None = None
        self._last_schedule_check = 0.0
        self._startup_at = utcnow()
        self.upscaler = None

    # ------------------------------------------------------------------ #
    # Управление жизненным циклом
    # ------------------------------------------------------------------ #
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._startup_at = utcnow()
        self._thread = threading.Thread(target=self._run, name="manga-tracker-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        login = self._login_thread
        if login is not None and login.is_alive():
            login.join(timeout=1)

    def _context(self, settings: dict[str, Any]) -> AdapterContext:
        return AdapterContext(config=self.config, settings=settings, browser_lock=self.browser_lock)

    # ------------------------------------------------------------------ #
    # Вход в браузере
    # ------------------------------------------------------------------ #
    def open_login_browser(self, url: str) -> bool:
        """Открывает видимый Chromium с постоянным профилем. False — окно уже открыто."""
        if self._login_thread is not None and self._login_thread.is_alive():
            return False

        def run_login() -> None:
            try:
                with self.db.session() as session:
                    settings = get_settings(session, self.config)
                with self.browser_lock:
                    profile_dir = str(settings["browser_profile_dir"])
                    Path(profile_dir).mkdir(parents=True, exist_ok=True)
                    command = visible_browser_command(profile_dir, url)
                    proc = subprocess.Popen(
                        command,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    try:
                        # Окно открыто, пока пользователь сам его не закроет.
                        while not self._stop.is_set() and proc.poll() is None:
                            time.sleep(0.5)
                    finally:
                        if proc.poll() is None:
                            proc.terminate()
                            try:
                                proc.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                proc.kill()
            except Exception as exc:  # noqa: BLE001
                logger.warning("Не удалось открыть окно входа: %s", exc)

        self._login_thread = threading.Thread(target=run_login, name="manga-tracker-login", daemon=True)
        self._login_thread.start()
        return True

    # ------------------------------------------------------------------ #
    # Основной цикл
    # ------------------------------------------------------------------ #
    def _run(self) -> None:
        try:
            recovered = recover_interrupted_jobs(self.db)
            if recovered:
                logger.warning("После перезапуска помечено прерванных задач: %s", recovered)
            with self.db.session() as session:
                settings = get_settings(session, self.config)
            cleanup_temp_dirs(self.config, settings)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Ошибка инициализации воркера: %s", exc)

        while not self._stop.is_set():
            try:
                did_work = False
                job_id = claim_next_job(self.db)
                if job_id is not None:
                    did_work = True
                    with self.db.session() as session:
                        settings = get_settings(session, self.config)
                    context = self._context(settings)
                    execute_job(self.db, context, job_id)
                    self._handle_download_next_step(job_id)

                now = time.monotonic()
                if not did_work and now - self._last_schedule_check >= 20.0:
                    self._last_schedule_check = now
                    self._schedule_due()

                if not did_work:
                    self._stop.wait(1.0)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Необработанная ошибка фонового воркера: %s", exc)
                self._stop.wait(3.0)

    def _handle_download_next_step(self, job_id: int) -> None:
        """Выполняет выбранное действие после успешного скачивания главы."""
        import json

        from .library import connect_chapter_to_translation, resolve_library_root
        from .models import Job

        with self.db.session() as session:
            job = session.get(Job, job_id)
            if job is None or job.type != "download_chapter" or job.status != "succeeded":
                return
            if job.chapter_id is None or not job.payload:
                return
            try:
                payload = json.loads(job.payload)
            except ValueError:
                return
            next_step = str(payload.get("next_step") or "none")
            chapter_id = int(job.chapter_id)
            if next_step == "translation":
                root = resolve_library_root(session, self.config)
                try:
                    connect_chapter_to_translation(
                        session, root, chapter_id, mode="without_upscale"
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Глава %s скачана, но не подключена к переводу: %s", chapter_id, exc
                    )
            elif next_step == "upscale":
                if self.upscaler is not None:
                    try:
                        self.upscaler.start_chapter(chapter_id)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "Глава %s скачана, но апскейл не запущен: %s", chapter_id, exc
                        )

    def _schedule_due(self) -> None:
        with self.db.session() as session:
            settings = get_settings(session, self.config)
            due_ids = list_due_series(
                session, self.config, settings, startup_at=self._startup_at
            )
            # Не ставим в очередь проверки всех тайтлов разом (особенно при
            # запуске, когда просрочено много источников): берём по одной
            # проверке за цикл, чтобы очередь не блокировалась надолго.
            if due_ids:
                series_id = due_ids[0]
                enqueue_check(session, series_id)
                logger.info("Запланирована проверка тайтла: %s", series_id)
