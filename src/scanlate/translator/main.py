# main.py
# Точка входа FastAPI бэкенда с чистым выводом в консоль
# Импорт config обязан идти раньше ML-библиотек: он задаёт HF_HOME и TORCH_HOME.
from scanlate.translator import config  # noqa: F401
from contextlib import asynccontextmanager
from typing import Any, cast
import os
import warnings
import logging
from fastapi import FastAPI
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
import pillow_heif

# Отключаем предупреждения при старте
warnings.filterwarnings("ignore")
logging.getLogger("transformers").setLevel(logging.ERROR)
logging.getLogger("ultralytics").setLevel(logging.ERROR)
from scanlate.translator import database
from scanlate.translator.routers import ai, projects, pages, chapters, dictionary, fonts
from scanlate.translator.services.library_paths import validate_paths_on_startup
from scanlate.translator.services.prompts import ensure_editable_prompt

# Регистрация поддержки форматов AVIF и HEIF в Pillow
pillow_heif.register_heif_opener()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Инициализация базы данных и загрузка ML-моделей при старте приложения."""
    print("\n" + "=" * 50)
    print("  Manga Translator Backend (FastAPI)")
    print("=" * 50)

    database.init_db()
    violations = validate_paths_on_startup()
    if violations:
        first = violations[0]
        raise RuntimeError(
            f"Пути БД переводчика вне библиотеки: {len(violations)} "
            f"(например, {first['table']} #{first['id']}: {first['path']})"
        )
    print("[1/3] База данных SQLite подключена.")
    # Тяжёлые ML-модели (torch/cv2/transformers) грузятся лениво при первом
    # реальном запросе OCR/детекции/клина — старт сервера не должен их ждать.
    print("[2/3] ML-модели загружаются по требованию.")
    print("[3/3] Модуль LaMa Inpainting подключится при первом использовании.")

    try:
        prompt_path = ensure_editable_prompt()
        print(f"[Prompt] Инструкция для LLM: {prompt_path}")
    except Exception as exc:  # noqa: BLE001
        print(f"[Prompt] Не удалось подготовить файл инструкции: {exc}")

    # Локальный японско-русский словарь проверяем в фоне: полный COUNT по
    # большой SQLite-базе не должен задерживать открытие интерфейса.
    try:
        import threading

        def _warm_dictionary_background() -> None:
            try:
                from scanlate.translator.services.dictionary import (
                    download_and_build_dictionaries,
                    get_dictionary_status,
                )

                dict_stat = get_dictionary_status()
                if not dict_stat.get("is_full_dictionary_loaded"):
                    print("[Dict] Полная база словаря не найдена — запускаю фоновую загрузку Warodai + JMdict RU...")
                    download_and_build_dictionaries()
                else:
                    print(f"[Dict] Локальный словарь готов ({dict_stat.get('total_entries')} статей).")
            except Exception as e:  # noqa: BLE001
                print(f"[Dict] Не удалось проверить локальный словарь: {e}")

        threading.Thread(target=_warm_dictionary_background, daemon=True).start()
    except Exception as e:
        print(f"[Dict] Не удалось запустить фоновую проверку словаря: {e}")

    print("🚀 API переводчика доступно по пути /translator (единый сервер Standard Scanlate)")
    print("=" * 50 + "\n")
    yield


_allowed_origins = os.getenv(
    "MANGA_ALLOWED_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8765,http://127.0.0.1:8765,http://localhost:8000,http://127.0.0.1:8000",
)
allowed_origins = [origin.strip() for origin in _allowed_origins.split(",") if origin.strip()]

middleware = [
    Middleware(
        cast(Any, CORSMiddleware),
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
]

app = FastAPI(
    title="Manga Translator BFF",
    description="Локальный бэкенд для детекции, распознавания и перевода манги",
    version="2.0.0",
    lifespan=lifespan,
    middleware=middleware,
)

# Подключение роутеров API
app.include_router(ai.router)
app.include_router(projects.router)
app.include_router(pages.router)
app.include_router(chapters.router)
app.include_router(dictionary.router)
app.include_router(fonts.router)


# В main.py добавить фильтр логов для uvicorn.access:
class IgnoreExternalPollsFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return "/health" not in msg and "/v1/models" not in msg

logging.getLogger("uvicorn.access").addFilter(IgnoreExternalPollsFilter())


@app.get("/")
@app.get("/health")
def health_check():
    return {"status": "ok", "service": "Manga Translator BFF"}


@app.get("/v1/models")
def openai_models_stub():
    """Заглушка для внешних AI-расширений (Kilo Code и др.), опрашивающих порт 8000."""
    return {"object": "list", "data": []}