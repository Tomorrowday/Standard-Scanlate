"""Ядро обновлений: проверка GitHub Releases, загрузка, установка, бэкапы.

Модуль использует только стандартную библиотеку, чтобы запускаться до
синхронизации зависимостей новым ``uv sync``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import quote, unquote, urlparse
from typing import Any

DEFAULT_GITHUB_REPO = os.environ.get("MANGA_GITHUB_REPO", "Tomorrowday/Standard-Scanlate").strip()
USER_AGENT = "Standard-Scanlate-Updater"
CHECK_CACHE_TTL_SEC = 6 * 3600
UPDATE_CHECK_ENV = "MANGA_UPDATE_CHECK"

# Эти пути никогда не перезаписываются архивом обновления.
PROTECTED_TOP_LEVEL = {
    ".git",
    ".venv",
    "venv",
    "data",
    "models",
    "logs",
    "projects",
    "output",
    "library",
    "fonts",
    "tools",
    "Ultralytics",
    "node_modules",
    ".pytest_cache",
}
# start.bat — стабильный bootstrap, который сам вызывает updater и не должен
# перезаписываться во время собственного выполнения (иначе cmd может прерваться).
# Логика запуска вынесена в scripts/run_scanlate.bat и обновляется безопасно.
PROTECTED_EXACT = {".env", ".env.local", "start.bat"}
PROTECTED_PREFIXES = (
    "frontend/web/node_modules/",
    "frontend/translator_ui/node_modules/",
    "frontend/translator_ui/.next/",
    "frontend/web/.next/",
)


def project_root(root: Path | str | None = None) -> Path:
    if root is not None:
        return Path(root).expanduser().resolve()
    # src/scanlate/updater/core.py -> корень проекта
    return Path(__file__).resolve().parents[3]


def github_repo() -> str:
    return (os.environ.get("MANGA_GITHUB_REPO") or DEFAULT_GITHUB_REPO).strip()


def current_version(root: Path | None = None) -> str:
    try:
        from scanlate import __version__

        return __version__
    except Exception:
        pass
    root = project_root(root)
    init_file = root / "src" / "scanlate" / "__init__.py"
    if init_file.is_file():
        match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', init_file.read_text(encoding="utf-8"))
        if match:
            return match.group(1)
    return "0.0.0"


def _parse_version(value: str) -> tuple[int, ...]:
    cleaned = (value or "").strip().lstrip("vV")
    # Отбрасываем суффикс pre-release/build для сравнения числовой части.
    main = re.split(r"[-+]", cleaned, maxsplit=1)[0]
    parts: list[int] = []
    for chunk in main.split("."):
        match = re.match(r"(\d+)", chunk)
        parts.append(int(match.group(1)) if match else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer_version(candidate: str, current: str) -> bool:
    return _parse_version(candidate) > _parse_version(current)


def updates_dir(root: Path) -> Path:
    path = project_root(root) / "data" / "updates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def pending_path(root: Path) -> Path:
    return updates_dir(root) / "pending.json"


def is_git_checkout(root: Path | None = None) -> bool:
    return (project_root(root) / ".git").exists()


def _update_check_enabled() -> bool:
    return (os.environ.get(UPDATE_CHECK_ENV) or "1").strip().lower() not in {"0", "false", "off", "no"}


def _http_get_json(url: str, timeout: float = 8.0) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"{USER_AGENT}/{current_version()}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read().decode("utf-8")
    payload = json.loads(data)
    if not isinstance(payload, dict):
        raise ValueError("GitHub API вернул неожиданный ответ")
    return payload


APP_ARCHIVE_PATTERN = re.compile(r"^standard-scanlate-v.+\.zip$", re.IGNORECASE)


def _select_asset(assets: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Выбирает zip приложения (не pack моделей) и файл контрольной суммы."""
    app_zip: dict[str, Any] | None = None
    any_zip: dict[str, Any] | None = None
    checksum_asset: dict[str, Any] | None = None
    for asset in assets:
        name = str(asset.get("name") or "")
        lower = name.lower()
        if lower.endswith(".zip"):
            if APP_ARCHIVE_PATTERN.match(name) and app_zip is None:
                app_zip = asset
            elif any_zip is None:
                any_zip = asset
        elif lower.endswith(".sha256") and checksum_asset is None:
            checksum_asset = asset
    return app_zip or any_zip, checksum_asset


def _release_payload(release: dict[str, Any]) -> dict[str, Any]:
    tag = str(release.get("tag_name") or release.get("name") or "").strip()
    version = tag.lstrip("vV")
    assets = [item for item in (release.get("assets") or []) if isinstance(item, dict)]
    zip_asset, checksum_asset = _select_asset(assets)
    return {
        "tag": tag,
        "latest_version": version,
        "release_name": release.get("name") or tag,
        "notes": release.get("body") or "",
        "release_url": release.get("html_url") or f"https://github.com/{github_repo()}/releases",
        "published_at": release.get("published_at"),
        "asset": zip_asset,
        "checksum_asset": checksum_asset,
    }


def _release_from_tag(repo: str, tag: str) -> dict[str, Any]:
    clean_tag = tag.strip()
    version = clean_tag.lstrip("vV")
    zip_name = f"Standard-Scanlate-v{version}.zip"
    checksum_name = zip_name + ".sha256"
    encoded_tag = quote(clean_tag, safe="")
    download_base = f"https://github.com/{repo}/releases/download/{encoded_tag}"
    return {
        "tag": clean_tag,
        "latest_version": version,
        "release_name": clean_tag,
        "notes": "",
        "release_url": f"https://github.com/{repo}/releases/tag/{encoded_tag}",
        "published_at": None,
        "asset": {
            "name": zip_name,
            "browser_download_url": f"{download_base}/{zip_name}",
        },
        "checksum_asset": {
            "name": checksum_name,
            "browser_download_url": f"{download_base}/{checksum_name}",
        },
    }


def _fetch_latest_release_via_web(repo: str, timeout: float = 8.0) -> dict[str, Any]:
    """Резервная проверка через редирект github.com/.../releases/latest (без API-лимита)."""
    url = f"https://github.com/{repo}/releases/latest"
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"{USER_AGENT}/{current_version()}",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        final_url = response.geturl()
    marker = "/releases/tag/"
    path = urlparse(final_url).path
    if marker not in path:
        raise ValueError("GitHub не вернул ссылку на последний релиз")
    tag = unquote(path.split(marker, 1)[1].strip("/").split("/", 1)[0])
    if not tag:
        raise ValueError("GitHub не вернул тег последнего релиза")
    return _release_from_tag(repo, tag)


def _cache_file(root: Path | None) -> Path:
    return updates_dir(root or project_root()) / "check_cache.json"


def _read_cache(root: Path | None) -> dict[str, Any] | None:
    path = _cache_file(root)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError):
        return None


def check_for_update(
    root: Path | str | None = None,
    *,
    force: bool = False,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Проверяет последний релиз на GitHub. Сетевые ошибки возвращаются в поле error."""
    base = project_root(root)
    current = current_version(base)
    result: dict[str, Any] = {
        "current_version": current,
        "latest_version": current,
        "tag": None,
        "update_available": False,
        "release_name": None,
        "notes": "",
        "release_url": f"https://github.com/{github_repo()}/releases",
        "published_at": None,
        "asset": None,
        "checksum_asset": None,
        "checked_at": int(time.time()),
        "disabled": False,
        "error": None,
        "mode": "git" if is_git_checkout(base) else "archive",
        "auto_apply": True,
        "pending": get_pending(base),
    }
    if not _update_check_enabled() and not force:
        result["disabled"] = True
        result["auto_apply"] = False
        return result

    cache = _read_cache(base)
    if not force and cache and isinstance(cache.get("release"), dict):
        checked_at = int(cache.get("checked_at") or 0)
        if int(time.time()) - checked_at < CHECK_CACHE_TTL_SEC:
            release = cache["release"]
        else:
            release = None
    else:
        release = None

    if force or release is None:
        repo = github_repo()
        if "/" not in repo:
            result["error"] = "Не задан репозиторий GitHub (MANGA_GITHUB_REPO)"
            return result
        try:
            release = _release_payload(
                _http_get_json(f"https://api.github.com/repos/{repo}/releases/latest", timeout=timeout)
            )
        except Exception as api_exc:
            # При исчерпании анонимного лимита GitHub API (403/429) или других
            # сбоях API пробуем публичный редирект страницы релиза.
            try:
                release = _fetch_latest_release_via_web(repo, timeout=timeout)
            except Exception:
                if isinstance(api_exc, urllib.error.HTTPError):
                    if api_exc.code == 404:
                        result["error"] = "На GitHub ещё нет опубликованных релизов"
                    elif api_exc.code in {403, 429}:
                        result["error"] = "GitHub временно ограничил запросы, попробуйте позже"
                    else:
                        result["error"] = f"Ошибка GitHub API: HTTP {api_exc.code}"
                else:
                    result["error"] = f"Не удалось проверить обновления: {api_exc}"
                if cache and isinstance(cache.get("release"), dict):
                    release = cache["release"]
                else:
                    return result
        try:
            cache_path = _cache_file(base)
            cache_path.write_text(
                json.dumps({"checked_at": int(time.time()), "release": release}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    latest = str(release.get("latest_version") or "")
    result.update(
        {
            "latest_version": latest or current,
            "tag": release.get("tag"),
            "release_name": release.get("release_name"),
            "notes": release.get("notes") or "",
            "release_url": release.get("release_url"),
            "published_at": release.get("published_at"),
            "asset": release.get("asset") if isinstance(release.get("asset"), dict) else None,
            "checksum_asset": release.get("checksum_asset") if isinstance(release.get("checksum_asset"), dict) else None,
            "update_available": bool(latest and is_newer_version(latest, current)),
        }
    )
    return result


def get_pending(root: Path | str | None = None) -> dict[str, Any] | None:
    path = pending_path(root or project_root())
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return None
        archive = Path(str(payload.get("archive_path") or ""))
        if not archive.is_absolute():
            archive = project_root(root) / archive
        payload["archive_path"] = str(archive)
        return payload
    except (OSError, ValueError):
        return None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_file(url: str, target: Path, timeout: float = 60.0) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": f"{USER_AGENT}/{current_version()}", "Accept": "application/octet-stream"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response, tmp.open("wb") as handle:
            while True:
                chunk = response.read(1024 * 256)
                if not chunk:
                    break
                handle.write(chunk)
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _download_checksum(url: str, timeout: float = 15.0) -> tuple[str, str | None]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": f"{USER_AGENT}/{current_version()}", "Accept": "application/octet-stream"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        text = response.read().decode("utf-8", "replace").strip()
    if not text:
        raise ValueError("пустой файл контрольной суммы")
    parts = text.split()
    checksum = parts[0].strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise ValueError("некорректный формат SHA-256")
    filename = parts[1].lstrip("*") if len(parts) > 1 else None
    return checksum, filename


def download_and_stage_update(
    root: Path | str | None = None,
    *,
    release: dict[str, Any] | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Скачивает архив последнего релиза, проверяет SHA-256 и создаёт pending-файл."""
    base = project_root(root)
    info = release or check_for_update(base, force=True)
    if info.get("error") and not info.get("update_available"):
        # Если проверка не удалась, но есть pending — возвращаем его.
        pending = get_pending(base)
        if pending:
            return pending
        raise RuntimeError(info.get("error") or "Не удалось проверить обновления")
    if not info.get("update_available"):
        raise RuntimeError("Обновление не требуется")
    if is_git_checkout(base):
        raise RuntimeError(
            "Проект запущен из git-клона: обновление применяется через git fast-forward при следующем запуске."
        )

    asset = info.get("asset")
    if not isinstance(asset, dict) or not asset.get("browser_download_url"):
        raise RuntimeError("В последнем релизе нет zip-архива обновления")

    latest_version = str(info["latest_version"])
    safe_version = re.sub(r"[^0-9A-Za-z._-]", "_", latest_version)
    archives_dir = updates_dir(base) / "archives"
    archive_path = archives_dir / f"Standard-Scanlate-v{safe_version}.zip"
    _download_file(str(asset["browser_download_url"]), archive_path, timeout=timeout)

    digest = str(asset.get("digest") or "").strip().lower()
    expected_sha: str | None = None
    if digest.startswith("sha256:"):
        expected_sha = digest.split(":", 1)[1]
    checksum_asset = info.get("checksum_asset")
    if checksum_asset and checksum_asset.get("browser_download_url"):
        checksum_sha, _filename = _download_checksum(str(checksum_asset["browser_download_url"]))
        if expected_sha and checksum_sha != expected_sha:
            raise RuntimeError("SHA-256 в .sha256 не совпадает с digest из GitHub API")
        expected_sha = checksum_sha
    if not expected_sha:
        archive_path.unlink(missing_ok=True)
        raise RuntimeError("В релизе отсутствует контрольная сумма SHA-256 — обновление отклонено")

    actual_sha = _sha256_file(archive_path)
    if actual_sha != expected_sha:
        archive_path.unlink(missing_ok=True)
        raise RuntimeError("Скачанный архив повреждён: SHA-256 не совпадает")

    pending = {
        "version": latest_version,
        "from_version": info.get("current_version") or current_version(base),
        "tag": info.get("tag"),
        "archive_path": str(archive_path),
        "relative_archive_path": archive_path.relative_to(base).as_posix(),
        "sha256": actual_sha,
        "size_bytes": archive_path.stat().st_size,
        "release_url": info.get("release_url"),
        "notes": info.get("notes") or "",
        "created_at": int(time.time()),
    }
    pending_path(base).write_text(json.dumps(pending, ensure_ascii=False, indent=2), encoding="utf-8")
    return pending


def _safe_archive_entries(zf: zipfile.ZipFile) -> list[tuple[zipfile.ZipInfo, str]]:
    entries = [info for info in zf.infolist() if not info.is_dir()]
    if not entries:
        return []
    names = [info.filename.replace("\\", "/") for info in entries]
    # Если архив упакован одной верхней папкой (например, Standard-Scanlate-v0.2.0/),
    # срезаем её, чтобы файлы легли в корень проекта.
    first_parts = {name.split("/", 1)[0] for name in names if "/" in name}
    if len(first_parts) == 1 and all("/" in name for name in names):
        prefix = next(iter(first_parts)) + "/"
        names = [name[len(prefix):] for name in names]
    result: list[tuple[zipfile.ZipInfo, str]] = []
    for info, name in zip(entries, names):
        normalized = name.replace("\\", "/").lstrip("/")
        if not normalized or normalized.startswith("../") or "/../" in normalized or normalized == "..":
            continue
        result.append((info, normalized))
    return result


def _is_protected(relative: str) -> bool:
    rel = relative.replace("\\", "/")
    top = rel.split("/", 1)[0]
    if top in PROTECTED_TOP_LEVEL or rel in PROTECTED_EXACT or top in PROTECTED_EXACT:
        return True
    if any(rel.startswith(prefix) for prefix in PROTECTED_PREFIXES):
        return True
    if "/__pycache__/" in f"/{rel}" or rel.endswith(".pyc") or rel.endswith(".pyo"):
        return True
    return False


def backup_sqlite_db(db_path: Path, destination: Path) -> Path | None:
    """Делает консистентную копию SQLite-базы через backup API."""
    if not db_path.is_file():
        return None
    destination.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(str(db_path))
    try:
        dst_conn = sqlite3.connect(str(destination))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()
    return destination


def _run_command(command: list[str], cwd: Path, *, timeout: float = 900.0) -> tuple[int, str]:
    child_env = os.environ.copy()
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["PYTHONUTF8"] = "1"
    try:
        completed = subprocess.run(
            command,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=child_env,
            shell=os.name == "nt" and Path(command[0]).suffix.lower() in {".cmd", ".bat"},
        )
        output = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
        return completed.returncode, output.strip()
    except Exception as exc:
        return 1, str(exc)


def find_uv(root: Path) -> str | None:
    """Ищет uv: сначала портативный из start.bat, затем в PATH."""
    local = root / "tools" / "uv" / "uv.exe"
    if local.is_file():
        return str(local)
    return shutil.which("uv") or shutil.which("uv.exe")


def _sync_python_deps(root: Path) -> None:
    uv = find_uv(root)
    if not uv:
        raise RuntimeError("uv не найден: не могу обновить Python-зависимости (uv sync --locked)")
    code, output = _run_command([uv, "sync", "--locked"], root)
    if code != 0:
        tail = output[-2000:] if output else f"код {code}"
        raise RuntimeError(f"uv sync --locked завершился с ошибкой:\n{tail}")


def apply_pending_update(root: Path | str | None = None, *, pending: dict[str, Any] | None = None) -> dict[str, Any]:
    """Применяет скачанный и проверенный архив обновления с бэкапом и откатом."""
    base = project_root(root)
    item = pending or get_pending(base)
    if not item:
        raise RuntimeError("Нет подготовленного обновления")
    archive_path = Path(str(item.get("archive_path") or ""))
    if not archive_path.is_absolute():
        archive_path = base / archive_path
    if not archive_path.is_file():
        raise RuntimeError(f"Архив обновления не найден: {archive_path}")
    expected_sha = str(item.get("sha256") or "").lower()
    if expected_sha and _sha256_file(archive_path) != expected_sha:
        raise RuntimeError("Архив обновления повреждён (SHA-256 не совпадает)")

    version = str(item.get("version") or "unknown")
    from_version = str(item.get("from_version") or current_version(base))
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    backup_root = base / "data" / "backups" / "updates" / f"{timestamp}_{from_version}_to_{version}"
    files_backup = backup_root / "files"
    files_backup.mkdir(parents=True, exist_ok=True)

    # 1. Бэкап единой БД до любых изменений кода/миграций.
    db_path = base / "data" / "scanlate.db"
    db_backup = backup_sqlite_db(db_path, backup_root / "scanlate.db")
    if db_backup:
        print(f"[update] Бэкап базы: {db_backup}")

    pyproject_path = base / "pyproject.toml"
    lock_path = base / "uv.lock"
    pyproject_before = pyproject_path.read_bytes() if pyproject_path.is_file() else None
    lock_before = lock_path.read_bytes() if lock_path.is_file() else None

    overwritten: list[str] = []
    created: list[str] = []
    try:
        with zipfile.ZipFile(archive_path, "r") as zf:
            entries = _safe_archive_entries(zf)
            if not entries:
                raise RuntimeError("Архив обновления пуст")
            for info, relative in entries:
                if _is_protected(relative):
                    continue
                target = (base / relative).resolve()
                try:
                    target.relative_to(base)
                except ValueError:
                    continue
                if relative in overwritten or relative in created:
                    continue
                backup_target = files_backup / relative
                if target.exists():
                    backup_target.parent.mkdir(parents=True, exist_ok=True)
                    if target.is_file():
                        shutil.copy2(target, backup_target)
                        overwritten.append(relative)
                    else:
                        # Архив содержит файл, а на месте директория — не трогаем.
                        continue
                else:
                    created.append(relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                tmp_target = target.with_name(target.name + ".update_tmp")
                with zf.open(info) as src, tmp_target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                os.replace(tmp_target, target)

        # 2. Если изменились зависимости — синхронизируем venv.
        deps_changed = (
            (pyproject_before is not None and pyproject_path.is_file() and pyproject_path.read_bytes() != pyproject_before)
            or (lock_before is not None and lock_path.is_file() and lock_path.read_bytes() != lock_before)
        )
        if deps_changed:
            print("[update] Зависимости изменились — выполняю uv sync --locked...")
            _sync_python_deps(base)

    except Exception:
        # Откат файлов на диск.
        for relative in reversed(created):
            target = base / relative
            try:
                if target.is_file():
                    target.unlink()
            except OSError:
                pass
        for relative in reversed(overwritten):
            source = files_backup / relative
            target = base / relative
            try:
                if source.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
            except OSError:
                pass
        raise

    pending_path(base).unlink(missing_ok=True)
    summary = {
        "version": version,
        "from_version": from_version,
        "applied_at": int(time.time()),
        "backup_dir": str(backup_root),
        "db_backup": str(db_backup) if db_backup else None,
        "files_updated": len(overwritten) + len(created),
        "deps_changed": deps_changed,
        "source": "archive",
        "frontend_ready": True,
    }
    last_path = updates_dir(base) / "last_update.json"
    try:
        last_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return summary


def read_last_update(root: Path | str | None = None) -> dict[str, Any] | None:
    path = updates_dir(root or project_root()) / "last_update.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError):
        return None


def _git(root: Path, *args: str, timeout: float = 120.0) -> tuple[int, str]:
    git = shutil.which("git")
    if not git:
        return 1, "git не установлен"
    return _run_command([git, *args], root, timeout=timeout)


def apply_git_update(root: Path | str | None = None) -> dict[str, Any]:
    """Обновляет git-клон через fast-forward, если рабочее дерево чистое."""
    base = project_root(root)
    code, status = _git(base, "status", "--porcelain", "--untracked-files=no")
    if code != 0:
        raise RuntimeError(f"git status завершился с ошибкой: {status}")
    if status.strip():
        return {"applied": False, "reason": "В git-клоне есть локальные изменения — автообновление пропущено."}
    code, branch = _git(base, "rev-parse", "--abbrev-ref", "HEAD")
    if code != 0 or not branch.strip() or branch.strip() == "HEAD":
        return {"applied": False, "reason": "Не удалось определить текущую git-ветку."}
    branch_name = branch.strip()
    code, upstream = _git(base, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    remote_ref = upstream.strip() if code == 0 and upstream.strip() else f"origin/{branch_name}"
    code, fetch_output = _git(base, "fetch", "--tags", "origin", timeout=180.0)
    if code != 0:
        raise RuntimeError(f"git fetch завершился с ошибкой: {fetch_output}")
    code, old_head = _git(base, "rev-parse", "HEAD")
    code2, new_head = _git(base, "rev-parse", remote_ref)
    if code != 0 or code2 != 0:
        return {"applied": False, "reason": f"Ветка {remote_ref} не найдена на origin."}
    old_head, new_head = old_head.strip(), new_head.strip()
    if old_head == new_head:
        return {"applied": False, "reason": "Обновлений нет."}
    code, ancestor = _git(base, "merge-base", "--is-ancestor", old_head, new_head)
    if code != 0:
        return {"applied": False, "reason": "Локальная ветка разошлась с origin — нужно ручное вмешательство."}
    code, changed = _git(base, "diff", "--name-only", old_head, new_head)
    changed_files = [line.strip() for line in changed.splitlines() if line.strip()] if code == 0 else []
    code, merge_output = _git(base, "merge", "--ff-only", new_head)
    if code != 0:
        raise RuntimeError(f"git merge --ff-only завершился с ошибкой: {merge_output}")

    if "pyproject.toml" in changed_files or "uv.lock" in changed_files:
        print("[update] Зависимости изменились — выполняю uv sync --locked...")
        _sync_python_deps(base)
    frontend_changed = any(item.startswith("frontend/") for item in changed_files)
    frontend_rebuilt = False
    if frontend_changed:
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if npm:
            print("[update] Интерфейс изменился — пересобираю фронтенды...")
            for relative in ("frontend/web", "frontend/translator_ui"):
                project_dir = base / relative
                if not (project_dir / "package.json").is_file():
                    continue
                if not (project_dir / "node_modules").is_dir():
                    _run_command([npm, "install", "--no-audit", "--no-fund"], project_dir, timeout=900.0)
                code, output = _run_command([npm, "run", "build"], project_dir, timeout=900.0)
                if code != 0:
                    raise RuntimeError(f"Сборка {relative} завершилась с ошибкой:\n{output[-1500:]}")
            frontend_rebuilt = True
        else:
            print("[update] Предупреждение: npm не найден, интерфейс не пересобран.")
    return {
        "applied": True,
        "from_commit": old_head[:12],
        "to_commit": new_head[:12],
        "changed_files": len(changed_files),
        "frontend_changed": frontend_changed,
        "frontend_rebuilt": frontend_rebuilt,
    }


def auto_update(root: Path | str | None = None) -> dict[str, Any]:
    """Вызывается из start.bat перед запуском: применить pending или обновить автоматически."""
    base = project_root(root)
    result: dict[str, Any] = {
        "applied": False,
        "current_version": current_version(base),
        "message": "",
        "error": None,
    }
    try:
        pending = get_pending(base)
        if pending and not is_git_checkout(base):
            print(f"[update] Применяю подготовленное обновление v{pending.get('version')} (было v{pending.get('from_version')})...")
            summary = apply_pending_update(base, pending=pending)
            result.update({"applied": True, "version": summary["version"], "message": f"Обновлено до v{summary['version']}"})
            print(f"[update] Готово: v{result['version']}. Бэкап: {summary['backup_dir']}")
            return result

        if not _update_check_enabled():
            result["message"] = "Проверка обновлений отключена (MANGA_UPDATE_CHECK=0)"
            print(f"[update] {result['message']}")
            return result

        info = check_for_update(base, force=True, timeout=6.0)
        if info.get("error") and not info.get("update_available"):
            result["message"] = info["error"]
            print(f"[update] {result['message']}", file=sys.stderr)
            return result
        if not info.get("update_available"):
            result["latest_version"] = info.get("latest_version")
            result["message"] = "Обновлений нет"
            print(f"[update] {result['message']}")
            return result

        latest = info["latest_version"]
        print(f"[update] Доступна версия v{latest} (установлена v{info['current_version']}).")
        if is_git_checkout(base):
            git_result = apply_git_update(base)
            if git_result.get("applied"):
                frontend_ready = not git_result.get("frontend_changed") or bool(git_result.get("frontend_rebuilt"))
                git_summary = {
                    "version": latest,
                    "from_version": info.get("current_version") or current_version(base),
                    "applied_at": int(time.time()),
                    "source": "git",
                    "from_commit": git_result.get("from_commit"),
                    "to_commit": git_result.get("to_commit"),
                    "changed_files": git_result.get("changed_files"),
                    "frontend_changed": bool(git_result.get("frontend_changed")),
                    "frontend_rebuilt": bool(git_result.get("frontend_rebuilt")),
                    "frontend_ready": frontend_ready,
                }
                try:
                    last_path = updates_dir(base) / "last_update.json"
                    last_path.write_text(json.dumps(git_summary, ensure_ascii=False, indent=2), encoding="utf-8")
                except OSError:
                    pass
                result.update({"applied": True, "version": latest, "message": f"Обновлено через git до v{latest}"})
                print(f"[update] {result['message']}")
            else:
                result["message"] = str(git_result.get("reason") or "git-обновление не применено")
                print(f"[update] {result['message']}")
            return result

        print("[update] Скачиваю и устанавливаю обновление...")
        pending = download_and_stage_update(base, release=info, timeout=300.0)
        summary = apply_pending_update(base, pending=pending)
        result.update({"applied": True, "version": summary["version"], "message": f"Обновлено до v{summary['version']}"})
        print(f"[update] Готово: v{result['version']}. Бэкап: {summary['backup_dir']}")
    except Exception as exc:
        result["error"] = str(exc)
        result["message"] = f"Автообновление не применено: {exc}"
        print(f"[update] {result['message']}", file=sys.stderr)
    return result


__all__ = [
    "DEFAULT_GITHUB_REPO",
    "apply_git_update",
    "apply_pending_update",
    "auto_update",
    "backup_sqlite_db",
    "check_for_update",
    "current_version",
    "download_and_stage_update",
    "find_uv",
    "get_pending",
    "is_git_checkout",
    "is_newer_version",
    "project_root",
    "read_last_update",
    "updates_dir",
]
