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
- Отдельно устанавливать Python/uv не нужно: `start.bat` при первом запуске сам скачает портативный [uv](https://docs.astral.sh/uv/) в `tools\uv`, а uv — Python **3.11** по `.python-version` и зависимости из `uv.lock`.
- **NVIDIA GPU** рекомендуется: PyTorch ставится с CUDA 12.8 и поддерживает Volta/Turing/Ampere/Ada/Blackwell (`sm_70+`: V100, GTX 16xx, RTX 20xx и новее). Для CUDA нужен свежий драйвер NVIDIA. На старых Pascal/Maxwell (GTX 10xx и старше) CUDA-ядер в сборке нет — приложение автоматически перейдёт на CPU. На машине без NVIDIA всё тоже работает: трекер, библиотека и интерфейс доступны полностью, а OCR/LaMa/апскейл — медленнее.
- **Node.js 20+** нужен только для сборки интерфейса из исходников (git-клон или первая сборка без готового архива). В release-архиве интерфейс уже собран.
- Для апскейла (необязательно) — [MangaJaNaiConverterGui](https://github.com/the-database/MangaJaNaiConverterGui) и его headless-бэкенд `mangajanai_upscale.exe`.

## Установка для пользователей (release-архив)

1. Скачайте последний архив `Standard-Scanlate-vX.Y.Z.zip` со страницы [Releases](https://github.com/Tomorrowday/Standard-Scanlate/releases) и распакуйте в любую папку.
2. Запустите `start.bat` — больше ничего устанавливать не нужно.
   - Если `uv` не найден, `start.bat` скачает портативную версию в `tools\uv` (интернет нужен только для скачивания).
   - При первом запуске он создаст `.venv`, скачает зависимости, установит Chromium для Playwright и откроет `http://127.0.0.1:8765`.
   - `start.bat` **сам проверяет и устанавливает обновления** перед запуском приложения. Перед обновлением делается бэкап `data/scanlate.db` в `data/backups/updates/`.
3. Откройте **Настройки → Модели** и скачайте обязательные модели кнопкой **«Скачать обязательные»** (или по одной / вручную — см. [docs/MODELS.md](docs/MODELS.md)). Веса не входят в release-архив и скачиваются отдельно с HuggingFace.
4. При необходимости поправьте `.env` (скопируйте из `.env.example`).
5. Шрифты манги в релиз не входят. Если нужны свои — положите `.ttf`/`.otf`/`.woff`/`.woff2` в папку `fonts/` в корне проекта; без них используется системный шрифт.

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
uv run python scripts/build_release.py --version v0.1.2 --output-dir release
```

## Модели

Веса **не входят** в git и release-архив — они скачиваются отдельно. Статус, пути, ссылки и кнопки загрузки — в **Настройках → Модели** и в [docs/MODELS.md](docs/MODELS.md). Коротко:

- **Обязательные:** детектор баблов (YOLO), LaMa `anime-manga-big-lama.pt`, базовая рекомендуемая OCR — Hayai OCR v2.7 Supernova. Версии авторских моделей детектора и brush U-Net выбираются автоматически из HuggingFace-репозиториев. В Настройках есть кнопка **«Скачать обязательные»** — она загрузит всё недостающее.
- **Опциональные:** brush U-Net маски текста, запасная Manga OCR Base, дополнительные OCR-модели в `models/ocr/<имя>/`. У опциональных моделей в Настройках есть кнопка удаления скачанных файлов.
- Папка моделей по умолчанию — `<проект>/models`, можно вынести через `MANGA_MODELS_DIR`.
- Стандартные модели можно скачать кнопкой в интерфейсе или командой `hf download ...`; кастомные OCR-модели с `trust_remote_code` можно положить вручную, интерфейс проверит наличие файлов.
- При использовании японского NLP (GiNZA) нужная языковая модель подгружается с HuggingFace автоматически при первом обращении.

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
- `MANGA_FONTS_DIR` — папка шрифтов манги (по умолчанию `<проект>/fonts`; можно добавлять свои `.ttf`/`.otf`/`.woff`/`.woff2`).

`.env` в git не попадает.

## Данные и .gitignore

В репозиторий не входят пользовательские данные и веса:

- `data/` — SQLite-базы (`data/scanlate.db`), словари, профиль браузера, бэкапы, обновления;
- `models/` — все веса и кэш HuggingFace/PyTorch;
- `library/` — страницы этапов, `.tmp`, `.trash`, кэш миниатюр;
- `fonts/` — шрифты пользователя (не распространяются с проектом);
- `tools/` — портативный `uv`, который скачивает `start.bat`;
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
- Код распространяется по лицензии [MIT](LICENSE). Веса моделей и шрифты в релиз не входят и скачиваются/добавляются пользователем отдельно; у моделей свои условия — см. [docs/MODELS.md](docs/MODELS.md). `anime-manga-big-lama` — перезалив сообщества, оригинальный источник не установлен.
