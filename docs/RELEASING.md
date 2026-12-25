# Как выпускать обновления

Автообновление пользователей работает через **GitHub Releases** репозитория
`Tomorrowday/Standard-Scanlate` (переопределяется `MANGA_GITHUB_REPO`).
Репозиторий должен быть **публичным**, базовая ветка — `main`.

## Первичная публикация

1. Создайте на GitHub **пустой** публичный репозиторий `Standard-Scanlate`
   (без README и .gitignore), базовая ветка `main`. Выбор SHA-256 для Git-репозитория
   не обязателен — можно оставить SHA-1.
2. В локальном проекте:

```powershell
git remote add origin https://github.com/Tomorrowday/Standard-Scanlate.git
git push -u origin main
```

3. Проверьте, что в репозиторий не попали `data/`, `models/`, `.env`,
   `library/`, `release/`, `fonts/`, `tools/`, `.venv/` и `node_modules/`.

## Выпуск новой версии

1. Обновите версию в `src/scanlate/__init__.py` (и синхронно в
   `src/scanlate/tracker/__init__.py`, `pyproject.toml`, `package.json`,
   `frontend/web/package.json`, `frontend/translator_ui/package.json`) и
   добавьте секцию с новой версией в начало `CHANGELOG.md` — именно из него
   показывается окно «Что нового» после обновления.
2. Поставьте тег на коммит из `main` и отправьте его:

```powershell
git tag v0.1.1
git push origin v0.1.1
```

3. GitHub Actions workflow **Release** (`.github/workflows/release.yml`):
   - проверит, что тег находится на `main`;
   - прогонит быстрые Python-тесты и тесты translator UI;
   - соберёт `frontend/web/dist` и `frontend/translator_ui/out`;
   - соберёт `Standard-Scanlate-v0.1.1.zip` с уже готовым интерфейсом и
     файл `Standard-Scanlate-v0.1.1.zip.sha256`;
   - создаст **черновик** релиза, загрузит архив и checksum, затем опубликует
     релиз (совместимо с *immutable releases*: после публикации ассеты и тег
     менять нельзя, поэтому исправления выпускайте новым тегом).

4. Обычные пользователи получат обновление автоматически при следующем
   запуске `start.bat`. Обновление скачивается, проверяется по SHA-256
   (digest из GitHub API и файл `.sha256`), сохраняется бэкап БД в
   `data/backups/updates/`, затем заменяются файлы (без `data/`, `models/`,
   `fonts/`, `tools/`, `.env`, `library/`, `.venv/`). При изменении
   `pyproject.toml`/`uv.lock` автоматически выполняется `uv sync --locked`.

Важно: `start.bat` — стабильный bootstrap, он не перезаписывается
обновлениями; логика запуска и сборки лежит в `scripts/run_scanlate.bat`, а
скачивание портативного `uv` — в `scripts/ensure_uv.bat`.
Не переименовывайте эти файлы без необходимости.

## Что не попадает в релиз

- `models/` — веса скачиваются пользователем отдельно через **Настройки → Модели**
  (кнопка «Скачать обязательные» или вручную). Не добавляйте их в zip приложения.
- `fonts/` — шрифты не распространяются с проектом.
- `tests/`, dev-скрипты из `scripts/`, `docs/RELEASING.md`, внутренние заметки —
  исключены в `scripts/build_release.py`.

Если когда-нибудь понадобится отдельный ассет с моделями, учитывайте, что
апдейтер выбирает только `Standard-Scanlate-v*.zip`, а не любой `.zip`.

## Локальная проверка

```powershell
uv run pytest -m "not heavy"
npm run test:translator
npm run build
uv run python scripts/build_release.py --version v0.1.1 --output-dir release
uv run python -m scanlate.models_cli status
```
