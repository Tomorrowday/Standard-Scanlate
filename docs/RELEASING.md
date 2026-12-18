# Как выпускать обновления

Автообновление пользователей работает через **GitHub Releases** репозитория
`Tomorrowday/Standard-Scanlate` (переопределяется `MANGA_GITHUB_REPO`).

## Первичная публикация

1. Создайте на GitHub **пустой** публичный репозиторий `Standard-Scanlate`
   (без README и .gitignore).
2. В локальном проекте:

```powershell
git remote add origin https://github.com/Tomorrowday/Standard-Scanlate.git
git push -u origin main
```

3. Проверьте, что в репозиторий не попали `data/`, `models/`, `.env`,
   `library/`, `release/`, `.venv/` и `node_modules/`.

## Выпуск новой версии

1. Обновите версию в `src/scanlate/__init__.py` (и при желании в
   `package.json`), закоммитьте изменения.
2. Поставьте тег и отправьте его:

```powershell
git tag v0.1.1
git push origin v0.1.1
```

3. GitHub Actions workflow **Release** (`.github/workflows/release.yml`):
   - прогонит быстрые тесты;
   - соберёт `frontend/web/dist` и `frontend/translator_ui/out`;
   - соберёт `Standard-Scanlate-v0.1.1.zip` с уже готовым интерфейсом и
     файл `Standard-Scanlate-v0.1.1.zip.sha256`;
   - опубликует GitHub Release с этими файлами.

4. Обычные пользователи получат обновление автоматически при следующем
   запуске `start.bat`. Обновление скачивается, проверяется по SHA-256,
   сохраняется бэкап БД в `data/backups/updates/`, затем заменяются файлы
   (без `data/`, `models/`, `.env`, `library/`, `.venv/`). При изменении
   `pyproject.toml`/`uv.lock` автоматически выполняется `uv sync --locked`.

Важно: `start.bat` — стабильный bootstrap, он не перезаписывается
обновлениями; логика запуска и сборки лежит в `scripts/run_scanlate.bat`.
Не переименовывайте эти файлы без необходимости.

## Локальная проверка

```powershell
uv run pytest -m "not heavy"
npm run build
uv run python scripts/build_release.py --version v0.1.1 --output-dir release
uv run python -m scanlate.models_cli status
```
