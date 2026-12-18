# Standard Scanlate

Локальный проект для полного цикла работы с мангой: **трекер глав**, **скачивание raw** с официальных площадок, **чистка сканов от водяных знаков**, **единая библиотека этапов**, **перевод (OCR, клин, перевод, вёрстка)**, **апскейл** и **склейка разворотов**.

- один backend `scanlate` (FastAPI) на `http://127.0.0.1:8765`;
- единый интерфейс: трекер, новинки, библиотека, чистка, перевод, апскейл, склейка, просмотр и настройки;
- редактор переводчика встроен в оболочку на маршруте `/translation`;
- общий слой inpainting LaMa для ретуши и клина;
- единая библиотека артефактов (по умолчанию `<папка проекта>/library`, путь настраивается).

Репозиторий: https://github.com/Tomorrowday/Standard-Scanlate

## Требования

- **Windows 10/11** (x64).
- [uv](https://docs.astral.sh/uv/) — сам скачает Python **3.11** по `.python-version` и поставит зависимости из `uv.lock`.
- **NVIDIA GPU** рекомендуется: PyTorch ставится с CUDA 12.8. На машине без NVIDIA приложение работает на CPU: трекер, библиотека и интерфейс доступны полностью, а OCR/LaMa/апскейл — медленнее.
- **Node.js 20+** нужен только для сборки интерфейса из исходников (git-клон или первая сборка без готового архива). В release-архиве интерфейс уже собран.
- Для апскейла (необязательно) — [MangaJaNaiConverterGui](https://github.com/the-database/MangaJaNaiConverterGui) и его headless-бэкенд `mangajanai_upscale.exe`.

## Установка для пользователей (release-архив)

1. Скачайте последний архив `Standard-Scanlate-vX.Y.Z.zip` со страницы [Releases](https://github.com/Tomorrowday/Standard-Scanlate/releases) и распакуйте в любую папку.
2. Установите [uv](https://docs.astral.sh/uv/), если его ещё нет.
3. Запустите `start.bat`.
   - При первом запуске он создаст `.venv`, скачает зависимости, установит Chromium для Playwright и откроет `http://127.0.0.1:8765`.
   - `start.bat` **сам проверяет и устанавливает обновления** перед запуском приложения. Перед обновлением делается бэкап `data/scanlate.db` в `data/backups/updates/`.
4. Откройте **Настройки → Модели** и скачайте обязательные модели (или положите вручную — см. [docs/MODELS.md](docs/MODELS.md)).
5. При необходимости поправьте `.env` (скопируйте из `.env.example`).

## Установка для разработки (git-клон)

```powershell
git clone https://github.com/Tomorrowday/Standard-Scanlate.git
cd Standard-Scanlate
uv sync --locked
npm run install:frontend
npm run build
uv run python -m scanlate
```

В git-клоне `start.bat` обновляется автоматически через `git fetch` + fast-forward `git merge`, если рабочее дерево чистое; при локальных изменениях автообновление пропускается. Если изменились фронтенды, updater сам пересоберёт их через npm (при наличии Node.js).

### Полезные команды

```powershell
# Запуск с перезагрузкой кода
uv run python -m scanlate --reload

# Быстрые тесты (без тяжёлых ML)
uv run pytest -m "not heavy"

# Тяжёлые ML-тесты (вручную, при наличии GPU и моделей)
uv run pytest -m heavy

# Проверка и загрузка моделей
uv run python -m scanlate.models_cli list
uv run python -m scanlate.models_cli status
uv run python -m scanlate.models_cli download detect-bubble-v3.3

# Проверка обновлений вручную (без установки)
uv run python -m scanlate.updater check

# Сборка release-архива локально
uv run python scripts/build_release.py --version v0.1.0 --output-dir release
```

## Модели

Веса **не входят** в git и release-архив. Статус, пути, ссылки и кнопки загрузки — в **Настройках → Модели** и в [docs/MODELS.md](docs/MODELS.md). Коротко:

- **Обязательные:** детектор баблов `v3.3.pt`, LaMa `anime-manga-big-lama.pt`, стандартный OCR `manga-ocr-base` (скачивается в кэш автоматически).
- **Опциональные:** brush U-Net (`brush/0.4-896.pt`), дополнительные OCR-модели в `models/ocr/<имя>/` (ручная загрузка или кнопка, если репозиторий доступен через `huggingface_hub`).
- Папка моделей по умолчанию — `<проект>/models`, можно вынести через `MANGA_MODELS_DIR`.
- Стандартные модели можно скачать кнопкой в интерфейсе или командой `hf download ...`; кастомные OCR-модели с `trust_remote_code` можно положить вручную, интерфейс проверит наличие файлов.

## Обновления

- Проверка и установка — автоматически при запуске `start.bat` (отключается `MANGA_UPDATE_CHECK=0` в `.env`).
- В интерфейсе **Настройки → Обновления** можно проверить наличие обновления, посмотреть список изменений и скачать архив заранее; он применится при следующем запуске.
- Release-архив содержит уже собранный интерфейс, поэтому обычным пользователям Node.js не нужен.
- При применении проверяется SHA-256 архива, сохраняются `data/`, `models/`, `.env`, `library/`, `.venv/`; при ошибке файлы откатываются.
- Перед миграциями БД автоматически делается бэкап в `data/backups/migrations/`.

## Переменные окружения

Смотрите `.env.example`:

- `MANGA_LIBRARY_ROOT` — корень единой библиотеки (по умолчанию `<проект>/library`);
- `MANGA_MODELS_DIR` — папка моделей (по умолчанию `<проект>/models`);
- `MANGA_DEVICE` — `auto` (по умолчанию), `cuda` или `cpu`; `MANGA_CUDA_DEVICE` — индекс GPU;
- `MANGA_UPDATE_CHECK` — `1`/`0`, автопроверка обновлений;
- `MANGA_GITHUB_REPO` — репозиторий релизов (по умолчанию `Tomorrowday/Standard-Scanlate`);
- `MANGA_UPSCALER_EXE` — путь к `mangajanai_upscale.exe`;
- `MANGA_UPSCALER_MODELS_DIR` — дополнительные каталоги ONNX-моделей через `;`;
- `MANGA_TRANSLATOR_URL` — адрес API переводчика;
- `OLLAMA_BASE_URL` — локальная Ollama;
- `GEMINI_API_KEY` — ключ Gemini, если используется.

`.env` в git не попадает.

## Данные и .gitignore

В репозиторий не входят пользовательские данные и веса:

- `data/` — SQLite-базы (`data/scanlate.db`), словари, профиль браузера, бэкапы, обновления;
- `models/` — все веса и кэш HuggingFace/PyTorch;
- `library/` — страницы этапов, `.tmp`, `.trash`, кэш миниатюр;
- `logs/`, `projects/`, `output/`, `release/`, `.env`, `.venv/`, `node_modules/`, сборки фронтендов.

Структура библиотеки: `series/<серия>/chapters/<глава>/{raw,translation,...}` (единая раскладка с sidecar-метаданными), тома — `series/<серия>/volumes/<том>/...`.

## Структура проекта

```text
Standard Scanlate/
  src/scanlate/
    __main__.py            # запуск: python -m scanlate
    main.py                # единое FastAPI-приложение
    core/device.py         # выбор устройства ML (CUDA/CPU) и диагностика
    models_catalog.py      # каталог моделей, статусы, загрузка с HuggingFace
    models_cli.py          # CLI моделей
    system_api.py          # API /api/system/* (система, модели, обновления)
    updater/               # автообновления (GitHub Releases / git)
    inpaint/               # общий LaMa inpainting
    tracker/               # трекер, библиотека, ретушь, склейка, скачивание
    translator/            # переводчик: OCR, детекция, клин, словарь, вёрстка, ML
  frontend/
    web/                   # React + Vite оболочка
    translator_ui/         # Next.js редактор переводчика (статический экспорт)
  scripts/                 # сборка релиза и служебные скрипты
  tests/                   # тесты трекера и переводчика
  alembic/                 # миграции SQLAlchemy
  docs/MODELS.md           # модели: ссылки, пути, команды, лицензии
  .github/workflows/       # CI и Release
  start.bat                # запуск и автообновление в один клик
```

## Ограничения и лицензии

- Приложение локальное и не содержит глав манги; скачивается только то, что доступно для чтения в вашей сессии на официальных площадках.
- Закрытые платные главы не обходятся; уважайте правила площадок и авторские права.
- Код распространяется по лицензии [MIT](LICENSE). Веса моделей скачиваются отдельно с HuggingFace и имеют собственные условия — см. [docs/MODELS.md](docs/MODELS.md). `anime-manga-big-lama` — перезалив сообщества, оригинальный источник не установлен.
