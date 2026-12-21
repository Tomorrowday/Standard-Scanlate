"""Единое FastAPI-приложение Standard Scanlate.

Один процесс и один порт:
  * `/` — API трекера, библиотеки, ретуши, склейки и веб-интерфейс проекта;
  * `/translator` — API переводчика (его прежние пути `/api/...` доступны
    как `/translator/api/...`);
  * `/translator-ui` — статическая сборка редактора перевода (Next.js),
    встроенная в общую оболочку через iframe на маршруте `/translation`.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response

from scanlate import __version__
from scanlate.tracker.config import Config
from scanlate.tracker.main import create_app as create_tracker_app
from scanlate.translator.main import app as translator_app


def _translator_ui_dist(config: Config) -> Path:
    if config.translator_ui_dist is not None:
        return Path(config.translator_ui_dist)
    return Path(config.base_dir) / "frontend" / "translator_ui" / "out"


class _TranslatorUIStaticFiles(StaticFiles):
    """Статика Next.js с корректным кешированием.

    index.html не должен кешироваться браузером: после пересборки в нём
    меняются хеши чанков, и старый HTML начинает ссылаться на уже удалённые
    файлы (404 на CSS/JS). Хешированные ассеты из ``_next/static``, наоборот,
    можно кешировать навсегда.
    """

    _IMMUTABLE_PREFIX = "_next/static/"

    async def get_response(self, path: str, scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code != 200:
            return response
        normalized = path.replace("\\", "/").lstrip("/")
        if normalized.startswith(self._IMMUTABLE_PREFIX):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif response.media_type == "text/html" or normalized in ("", "index.html"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        else:
            response.headers.setdefault("Cache-Control", "no-cache")
        return response


def create_unified_app(
    config: Config | None = None,
    *,
    start_worker: bool = True,
    migrate: bool = True,
) -> FastAPI:
    cfg = config or Config.from_env()
    tracker_app = create_tracker_app(cfg, start_worker=start_worker, migrate=migrate)
    translator_ui_dist = _translator_ui_dist(cfg).resolve()
    translator_ui_ready = (translator_ui_dist / "index.html").is_file()

    @asynccontextmanager
    async def lifespan(_application: FastAPI):
        # Оба доменных приложения сохраняют собственные lifespan-инициализации,
        # но работают в одном процессе uvicorn.
        async with tracker_app.router.lifespan_context(tracker_app):
            async with translator_app.router.lifespan_context(translator_app):
                yield

    application = FastAPI(
        title="Standard Scanlate",
        version=__version__,
        lifespan=lifespan,
    )

    # Редактор перевода собирается как статический экспорт Next.js и отдаётся
    # с того же адреса, что и API (без отдельного Node-процесса в продакшене).
    if translator_ui_ready:
        application.mount(
            "/translator-ui",
            _TranslatorUIStaticFiles(directory=str(translator_ui_dist), html=True),
            name="translator-ui",
        )
    else:
        @application.get("/translator-ui", include_in_schema=False)
        @application.get("/translator-ui/{path:path}", include_in_schema=False)
        def translator_ui_not_built(path: str = ""):
            if path.startswith("_next/") or "." in Path(path).name:
                return JSONResponse(status_code=404, content={"detail": "Файл интерфейса переводчика не найден"})
            return HTMLResponse(
                status_code=503,
                content=(
                    "<!doctype html><meta charset='utf-8'>"
                    "<body style='margin:0;padding:32px;background:#0e1014;color:#eef2f8;"
                    "font:14px/1.5 Segoe UI,Arial,sans-serif'>"
                    "<h2 style='margin:0 0 8px'>Интерфейс переводчика ещё не собран</h2>"
                    "<p style='color:#8a94a8'>Выполните в корне проекта: "
                    "<code>npm run build</code>, затем перезапустите приложение.</p></body>"
                ),
            )

    # Важен порядок: сначала более конкретные префиксы, затем SPA-оболочка.
    application.mount("/translator", translator_app)
    application.mount("/", tracker_app)
    return application


app = create_unified_app()


def create_app(config: Config | None = None, **kwargs: Any) -> FastAPI:
    """Совместимый алиас для тестов и внешних запусков."""
    return create_unified_app(config, **kwargs)
