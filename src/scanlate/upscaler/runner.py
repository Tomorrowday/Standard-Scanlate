"""Сборка команды MangaJaNai, выбор входа и атомарная установка результата."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path
from typing import Any, Iterable, Sequence

from PIL import Image

from scanlate.core.image_modes import image_has_color

from .backend import executable_prefix
from .config import DEFAULT_PROFILE, IMAGE_EXTENSIONS, UpscalerError


def natural_key(value: str) -> list[tuple[int, Any]]:
    parts = re.split(r"(\d+)", value)
    return [(0, int(part)) if part.isdigit() else (1, part.casefold()) for part in parts if part]


def _safe_name(name: str, fallback: str = "page") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return (cleaned or fallback)[:90]


def list_images(directory: str | Path) -> list[Path]:
    """Изображения в папке (без рекурсии и скрытых файлов), в естественном порядке."""
    path = Path(directory)
    if not path.is_dir():
        return []
    files: list[Path] = []
    try:
        entries = list(path.iterdir())
    except OSError:
        return []
    for entry in entries:
        if not entry.is_file() or entry.name.startswith("."):
            continue
        if entry.suffix.lower() in IMAGE_EXTENSIONS:
            files.append(entry)
    files.sort(key=lambda p: natural_key(p.name))
    return files


def retouch_output_names(raw_files: Sequence[Path]) -> dict[str, str]:
    """Ожидаемые имена результатов ретуши (как в студии ретуши)."""
    used: set[str] = set()
    mapping: dict[str, str] = {}
    for index, path in enumerate(raw_files):
        stem = _safe_name(path.stem, f"page_{index + 1:04d}")
        candidate = f"{stem}.png"
        if candidate.casefold() in used:
            candidate = f"{stem}_{index + 1:04d}.png"
        used.add(candidate.casefold())
        mapping[path.name] = candidate
    return mapping


def retouch_is_complete(raw_files: Sequence[Path], retouch_files: Sequence[Path]) -> bool:
    """Готова ли ретушь целиком: есть результат для каждой страницы raw."""
    if not retouch_files:
        return False
    if not raw_files:
        # Исходник raw удалён/отсутствует, но ретушь есть — используем её.
        return True
    names = {p.name.casefold() for p in retouch_files}
    stems = {p.stem.casefold() for p in retouch_files}
    expected = retouch_output_names(raw_files)
    for source in raw_files:
        expected_name = expected.get(source.name, f"{source.stem}.png").casefold()
        if expected_name not in names and source.stem.casefold() not in stems:
            return False
    return True


def select_input(chapter_dir: str | Path) -> dict[str, Any]:
    """Выбор входа апскейла: единая папка raw, иначе legacy-источники.

    Возвращает словарь с выбранным этапом/папкой/файлами и диагностикой.
    Ничего не создаёт на диске.
    """
    cdir = Path(chapter_dir)
    raw_files = list_images(cdir / "raw")
    retouch_files = list_images(cdir / "retouch")
    upscale_files = list_images(cdir / "upscale")
    legacy_files = list_images(cdir / "translation")
    if raw_files:
        stage = "raw"
        chosen = raw_files
        input_dir = cdir / "raw"
    elif retouch_files:
        stage = "retouch"
        chosen = retouch_files
        input_dir = cdir / "retouch"
    elif upscale_files:
        stage = "upscale"
        chosen = upscale_files
        input_dir = cdir / "upscale"
    elif legacy_files:
        stage = "translation"
        chosen = legacy_files
        input_dir = cdir / "translation"
    else:
        stage = None
        chosen = []
        input_dir = None
    return {
        "stage": stage,
        "dir": input_dir,
        "files": chosen,
        "raw_files": raw_files,
        "retouch_files": retouch_files,
        "legacy_files": legacy_files,
        "retouch_complete": bool(raw_files),
    }


def expected_output_names(input_files: Sequence[Path], format: str = "png") -> list[str]:
    names = [f"{path.stem}.{format}" for path in input_files]
    seen: dict[str, str] = {}
    for name in names:
        key = name.casefold()
        if key in seen:
            raise UpscalerError(
                f"Конфликт имён страниц после апскейла: {seen[key]} и {name}. "
                "Переименуйте исходные файлы, чтобы у них были разные основы имён."
            )
        seen[key] = name
    return names


def preserve_output_channel_layouts(
    input_files: Sequence[str | Path],
    output_dir: str | Path,
) -> None:
    """Вернуть выходным PNG ту же раскладку каналов, что была у исходника.

    Бэкенд превращает цветной RGBA в RGB, а серые страницы — в L. Для
    исходных RGBA-страниц сохраняем 32-битный RGBA, а серые страницы
    оставляем одноканальными 8-битными.
    """
    target_dir = Path(output_dir)
    for input_value in input_files:
        source_path = Path(input_value)
        output_path = target_dir / f"{source_path.stem}.png"
        if not output_path.is_file():
            continue
        try:
            with Image.open(source_path) as source:
                source.load()
                source_mode = source.mode
                source_color = image_has_color(source)
                source_alpha = None
                if source_mode in ("RGBA", "LA") or "transparency" in source.info:
                    source_alpha = source.convert("RGBA").getchannel("A")
                    source_alpha.load()

            with Image.open(output_path) as output:
                output.load()
                output_mode = output.mode
                if not source_color:
                    if output_mode != "L":
                        output.convert("L").save(output_path, format="PNG")
                    continue
                if source_alpha is not None:
                    if output_mode != "RGBA":
                        rgba = output.convert("RGBA")
                        if source_alpha.getextrema() != (255, 255):
                            alpha = source_alpha.resize(rgba.size, Image.Resampling.LANCZOS)
                            rgba.putalpha(alpha)
                        rgba.save(output_path, format="PNG")
                elif output_mode == "RGBA":
                    output.convert("RGB").save(output_path, format="PNG")
        except Exception:  # noqa: BLE001 - раскладка каналов не должна валить апскейл
            continue


def build_profile_args() -> list[str]:
    return list(DEFAULT_PROFILE["flags"])


def build_command(
    exe: str | Path,
    inputs: Sequence[str | Path],
    output_dir: str | Path,
    *,
    model_dirs: Iterable[str | Path] = (),
) -> list[str]:
    """Команда запуска headless-апскейлера с профилем по умолчанию."""
    if not inputs:
        raise UpscalerError("Нет входных страниц для апскейла")
    command = [*executable_prefix(exe)]
    command.extend(str(Path(p)) for p in inputs)
    command.extend(["-o", str(Path(output_dir))])
    command.extend(build_profile_args())
    for directory in model_dirs:
        command.extend(["-m", str(Path(directory))])
    return command


def fingerprint_files(files: Sequence[Path], *, tag: str | None = None) -> str:
    digest = hashlib.sha256()
    if tag:
        digest.update(f"{tag}|".encode("utf-8"))
    for path in files:
        try:
            stat = path.stat()
        except OSError:
            continue
        digest.update(f"{path.name}|{stat.st_size}|{stat.st_mtime_ns}\n".encode("utf-8", "surrogateescape"))
    return digest.hexdigest()


def _rmtree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def install_upscale_dir(
    tmp_dir: str | Path,
    target_dir: str | Path,
    backup_dir: str | Path,
) -> None:
    """Атомарно заменяет папку исходников raw готовым содержимым из ``.tmp/job-N``.

    Старая папка raw временно переносится в ``backup_dir``; при ошибке
    переноса возвращается на место. После успешного переноса резервная
    копия удаляется.
    """
    source = Path(tmp_dir)
    target = Path(target_dir)
    backup = Path(backup_dir)
    if not source.is_dir():
        raise UpscalerError(f"Временная папка результата не найдена: {source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if backup.exists():
        _rmtree(backup)
    moved_old = False
    try:
        if target.exists():
            os.replace(str(target), str(backup))
            moved_old = True
        os.replace(str(source), str(target))
    except Exception:
        if moved_old and backup.exists() and not target.exists():
            try:
                os.replace(str(backup), str(target))
            except OSError:
                pass
        raise
    if backup.exists():
        _rmtree(backup)


__all__ = [
    "build_command",
    "build_profile_args",
    "expected_output_names",
    "fingerprint_files",
    "install_upscale_dir",
    "list_images",
    "natural_key",
    "preserve_output_channel_layouts",
    "retouch_is_complete",
    "retouch_output_names",
    "select_input",
]
